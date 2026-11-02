// WebRTC audio for the interview room. The microphone track goes to the backend's
// RTCPeerConnection (aiortc) and the interviewer's voice arrives as a remote track played by an
// <audio autoplay> element. Signaling (offer/answer/ice) rides on ws.ts. There is no local
// playback queue, no client-side playback_done and no interrupted flush: the server paces the
// outbound track and drops unplayed audio itself (IMPLEMENTATION_PLAN.md › WebSocket protocol).
//
// Everything browser-specific is injectable so the signaling state machine is unit-testable.
//
// `onLog` gets `[rtc]` and `[media]` lines for the client log (AMI-56): ICE servers (hosts only),
// local candidate types, every ICE/connection/signaling state change, the selected pair and DTLS
// state once connected, audio bytes every 10 s, and getUserMedia and AudioContext results.

import type { Level } from './clientlog';
import { iceHosts } from './ice';

export type Signal =
	{ event: 'offer'; sdp: string } | { event: 'ice'; candidate: RTCIceCandidateInit };
export type SignalSender = (s: Signal) => void;

export type RtcPhase = 'idle' | 'mic' | 'offering' | 'connected' | 'closed';

export interface RtcDeps {
	createPeer: (config: RTCConfiguration) => RTCPeerConnection;
	getUserMedia: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
	/** Returns null where Web Audio is unavailable (tests); the level meter is then disabled. */
	createAudioContext: () => AudioContext | null;
}

export const MIC_CONSTRAINTS: MediaStreamConstraints = {
	audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 }
};

/** Mic constraints for a chosen input device (pre-join picker); default device when empty. */
export function micConstraints(deviceId?: string): MediaStreamConstraints {
	const base = MIC_CONSTRAINTS.audio as MediaTrackConstraints;
	return { audio: deviceId ? { ...base, deviceId: { exact: deviceId } } : base };
}

/** RMS of an analyser's current time-domain frame, 0..1. */
export function analyserRms(a: AnalyserNode | null): number {
	if (!a) return 0;
	const buf = new Float32Array(a.fftSize);
	a.getFloatTimeDomainData(buf);
	let sum = 0;
	for (const v of buf) sum += v * v;
	return Math.sqrt(sum / buf.length);
}

/** One second of mic activity: level from the analyser, RTP counters from getStats. */
export interface MicSample {
	rms: number;
	frames: number;
	bytes: number;
}

export const browserDeps = (): RtcDeps => ({
	createPeer: (config) => new RTCPeerConnection(config),
	getUserMedia: (c) => navigator.mediaDevices.getUserMedia(c),
	createAudioContext: () => (typeof AudioContext === 'undefined' ? null : new AudioContext())
});

/** How often a connected call reports its audio bytes. */
export const AUDIO_REPORT_MS = 10_000;

export class RtcSession {
	phase: RtcPhase = 'idle';
	private pc: RTCPeerConnection | null = null;
	private mic: MediaStream | null = null;
	private ctx: AudioContext | null = null;
	private analyser: AnalyserNode | null = null;
	private remoteAnalyser: AnalyserNode | null = null;
	private micEnabled = true;
	private lastBytes = 0;
	private lastPackets = 0;
	private pendingIce: RTCIceCandidateInit[] = [];
	private remoteSet = false;
	private statsTimer: ReturnType<typeof setInterval> | null = null;
	private audioOut = 0;
	private audioIn = 0;

	constructor(
		private readonly deps: RtcDeps = browserDeps(),
		private readonly onLog: (line: string, level?: Level) => void = () => {}
	) {}

	/** Step 1 (pre-join): open the microphone and the level meter. Calling it again switches the
	 *  input device; before Join that only replaces the local stream, nothing is connected yet. */
	async openMic(deviceId?: string): Promise<void> {
		this.onLog(
			`[media] getUserMedia audio, ${deviceId ? 'a chosen device' : 'the default device'}, echoCancellation noiseSuppression autoGainControl`,
			'debug'
		);
		let next: MediaStream;
		try {
			next = await this.deps.getUserMedia(micConstraints(deviceId));
		} catch (e) {
			const err = e as { name?: string; message?: string };
			this.onLog(
				`[media] getUserMedia audio failed: ${err.name ?? 'Error'}: ${err.message ?? String(e)}`,
				'error'
			);
			throw e;
		}
		const tracks = next.getAudioTracks();
		const rate = tracks[0]?.getSettings?.().sampleRate;
		this.onLog(
			`[media] microphone open: ${tracks.length} audio track(s)${rate ? `, ${rate} Hz` : ''}`
		);
		this.mic?.getTracks().forEach((t) => t.stop());
		this.mic = next;
		for (const t of next.getAudioTracks()) t.enabled = this.micEnabled;
		if (!this.ctx) {
			this.ctx = this.deps.createAudioContext();
			this.onLog(`[media] AudioContext ${this.ctx ? this.ctx.state : 'unavailable'}`);
		}
		if (this.ctx) {
			this.analyser = this.ctx.createAnalyser();
			this.analyser.fftSize = 2048;
			this.ctx.createMediaStreamSource(next).connect(this.analyser);
		}
		if (this.phase === 'idle') this.phase = 'mic';
	}

	/** Mute/unmute: the track keeps flowing as silence, so the connection is undisturbed. */
	setMicEnabled(on: boolean): void {
		this.micEnabled = on;
		for (const t of this.mic?.getAudioTracks() ?? []) t.enabled = on;
		this.onLog(on ? '[mic] unmuted' : '[mic] muted');
	}

	get isMicEnabled(): boolean {
		return this.micEnabled;
	}

	/** Current mic level (0..1) for the pre-join meter. */
	micLevel(): number {
		return this.micEnabled ? analyserRms(this.analyser) : 0;
	}

	/** Current level of the interviewer's voice (0..1), for the audio-reactive orb. */
	remoteLevel(): number {
		return analyserRms(this.remoteAnalyser);
	}

	/** 'running' once a user gesture has resumed the context; analysers read zeros otherwise. */
	get audioState(): AudioContextState | 'none' {
		return this.ctx?.state ?? 'none';
	}

	/**
	 * Browsers create an AudioContext 'suspended' without a user gesture (autoplay policy), and a
	 * suspended context feeds silence to every AnalyserNode. Call from a click (Join, a toggle).
	 */
	async resumeAudio(): Promise<void> {
		if (this.ctx && this.ctx.state === 'suspended') {
			try {
				await this.ctx.resume();
				this.onLog(`[media] AudioContext suspended→${this.ctx.state}`);
			} catch (e) {
				this.onLog('[media] AudioContext resume failed: ' + String(e), 'warn');
			}
		}
	}

	/**
	 * Step 2 (socket open): build the peer with `iceServers` (the backend's list, see ice.ts),
	 * attach the mic, wire the remote track to `remote`, create and send the offer. ICE
	 * candidates are trickled through `send` as they appear.
	 */
	async offer(
		send: SignalSender,
		remote: HTMLAudioElement | null,
		iceServers: RTCIceServer[]
	): Promise<string> {
		if (!this.mic) throw new Error('openMic() first');
		this.onLog(`[rtc] ICE servers: ${iceHosts(iceServers)}`);
		const pc = this.deps.createPeer({ iceServers });
		this.pc = pc;
		const gathered = new Map<string, number>();
		pc.onicegatheringstatechange = () => this.onLog(`[rtc] ice gathering ${pc.iceGatheringState}`);
		pc.oniceconnectionstatechange = () =>
			this.onLog(
				`[rtc] ice connection ${pc.iceConnectionState}`,
				pc.iceConnectionState === 'failed' || pc.iceConnectionState === 'disconnected'
					? 'warn'
					: 'info'
			);
		pc.onsignalingstatechange = () => this.onLog(`[rtc] signaling ${pc.signalingState}`, 'debug');
		for (const t of this.mic.getTracks()) pc.addTrack(t, this.mic);
		pc.ontrack = (e) => {
			const stream = e.streams[0];
			if (remote) remote.srcObject = stream;
			if (this.ctx && stream) {
				try {
					this.remoteAnalyser = this.ctx.createAnalyser();
					this.remoteAnalyser.fftSize = 1024;
					this.ctx.createMediaStreamSource(stream).connect(this.remoteAnalyser);
					// Chrome only feeds a remote WebRTC stream to Web Audio while it also plays in a
					// media element (`remote` above); make sure the context runs.
					void this.resumeAudio();
				} catch {
					this.remoteAnalyser = null; // level stays 0; playback is unaffected
				}
			}
			this.onLog('[rtc] interviewer track received');
		};
		pc.onconnectionstatechange = () => {
			const state = pc.connectionState;
			this.onLog(
				'[rtc] connection ' + state,
				state === 'failed' ? 'error' : state === 'disconnected' ? 'warn' : 'info'
			);
			if (state === 'connected') {
				this.phase = 'connected';
				void this.reportPair();
				this.statsTimer ??= setInterval(() => void this.reportAudio(), AUDIO_REPORT_MS);
			}
			if (state === 'failed' || state === 'closed') this.phase = 'closed';
		};
		pc.onicecandidate = (e) => {
			if (e.candidate) {
				const kind = `${e.candidate.type ?? 'unknown'}/${e.candidate.protocol ?? '?'}`;
				gathered.set(kind, (gathered.get(kind) ?? 0) + 1);
				this.onLog(`[rtc] local candidate ${kind}`, 'debug');
				send({ event: 'ice', candidate: e.candidate.toJSON() });
			} else {
				const total = [...gathered.values()].reduce((a, b) => a + b, 0);
				const kinds = [...gathered].map(([k, n]) => `${k} ${n}`).join(', ');
				this.onLog(
					`[rtc] gathered ${total} local candidate(s)${total ? ': ' + kinds : ''}`,
					total ? 'info' : 'warn'
				);
			}
		};
		const offer = await pc.createOffer({ offerToReceiveAudio: true });
		await pc.setLocalDescription(offer);
		const sdp = offer.sdp ?? '';
		send({ event: 'offer', sdp });
		this.phase = 'offering';
		this.onLog('[rtc] offer sent');
		return sdp;
	}

	async handleAnswer(sdp: string): Promise<void> {
		if (!this.pc) return;
		await this.pc.setRemoteDescription({ type: 'answer', sdp });
		this.remoteSet = true;
		this.onLog('[rtc] answer applied');
		for (const c of this.pendingIce.splice(0)) await this.addIce(c);
	}

	/** Remote candidates arriving before the answer are queued, as the browser requires. */
	async handleIce(candidate: RTCIceCandidateInit): Promise<void> {
		if (!this.remoteSet) {
			this.pendingIce.push(candidate);
			return;
		}
		await this.addIce(candidate);
	}

	private async addIce(candidate: RTCIceCandidateInit): Promise<void> {
		try {
			await this.pc?.addIceCandidate(candidate);
		} catch (e) {
			this.onLog('[rtc] ice error ' + String(e));
		}
	}

	/** Per-second mic report: analyser RMS plus outbound RTP deltas since the last call. */
	async sample(): Promise<MicSample> {
		const rms = analyserRms(this.analyser);
		let bytes = 0;
		let packets = 0;
		if (this.pc) {
			const stats = await this.pc.getStats();
			stats.forEach(
				(r: { type?: string; kind?: string; bytesSent?: number; packetsSent?: number }) => {
					if (r.type === 'outbound-rtp' && r.kind === 'audio') {
						bytes = r.bytesSent ?? 0;
						packets = r.packetsSent ?? 0;
					}
				}
			);
		}
		const out = { rms, frames: packets - this.lastPackets, bytes: bytes - this.lastBytes };
		this.lastBytes = bytes;
		this.lastPackets = packets;
		return out;
	}

	/** Once connected: which candidate pair carries the call (host, srflx or relay, and protocol),
	 *  and the DTLS state, from getStats. */
	private async reportPair(): Promise<void> {
		const pc = this.pc;
		if (!pc) return;
		try {
			const rows = new Map<string, Record<string, unknown>>();
			(await pc.getStats()).forEach((r: Record<string, unknown>) => rows.set(String(r.id), r));
			let pair: Record<string, unknown> | undefined;
			let dtls: unknown;
			for (const r of rows.values())
				if (r.type === 'transport') {
					dtls = r.dtlsState;
					if (r.selectedCandidatePairId) pair = rows.get(String(r.selectedCandidatePairId));
				}
			if (!pair)
				for (const r of rows.values())
					if (
						r.type === 'candidate-pair' &&
						(r.selected || (r.nominated && r.state === 'succeeded'))
					)
						pair = r;
			if (!pair) {
				this.onLog('[rtc] connected, but getStats has no selected candidate pair', 'warn');
				return;
			}
			const side = (id: unknown) => {
				const c = rows.get(String(id));
				return `${c?.candidateType ?? '?'}/${c?.protocol ?? '?'}`;
			};
			const rtt =
				typeof pair.currentRoundTripTime === 'number'
					? `, rtt ${Math.round(pair.currentRoundTripTime * 1000)}ms`
					: '';
			this.onLog(
				`[rtc] selected pair: local ${side(pair.localCandidateId)} ↔ remote ${side(pair.remoteCandidateId)}${rtt}; dtls ${dtls ?? 'unknown'}`
			);
		} catch (e) {
			this.onLog('[rtc] getStats failed: ' + String(e), 'warn');
		}
	}

	/** Every AUDIO_REPORT_MS while connected: audio bytes each way, so a silent leg shows. */
	private async reportAudio(): Promise<void> {
		const pc = this.pc;
		if (!pc) return;
		try {
			let out = 0;
			let inn = 0;
			(await pc.getStats()).forEach(
				(r: { type?: string; kind?: string; bytesSent?: number; bytesReceived?: number }) => {
					if (r.kind !== 'audio') return;
					if (r.type === 'outbound-rtp') out = r.bytesSent ?? 0;
					if (r.type === 'inbound-rtp') inn = r.bytesReceived ?? 0;
				}
			);
			this.onLog(
				`[rtc] audio sent ${out} bytes (+${out - this.audioOut}), received ${inn} bytes (+${inn - this.audioIn})`,
				out === this.audioOut || inn === this.audioIn ? 'warn' : 'debug'
			);
			this.audioOut = out;
			this.audioIn = inn;
		} catch (e) {
			this.onLog('[rtc] getStats failed: ' + String(e), 'warn');
		}
	}

	/** Ends the call's peer but keeps the microphone open, so joining again (the busy state's
	 *  Try again, AMI-58) needs no new permission prompt. */
	hangUp(): void {
		if (this.statsTimer) clearInterval(this.statsTimer);
		this.statsTimer = null;
		try {
			this.pc?.close();
		} catch {
			/* already closed */
		}
		this.pc = null;
		this.remoteAnalyser = null;
		this.pendingIce = [];
		this.remoteSet = false;
		this.audioOut = 0;
		this.audioIn = 0;
		this.lastBytes = 0;
		this.lastPackets = 0;
		if (this.mic) this.phase = 'mic';
		this.onLog('[rtc] peer closed; the microphone stays open');
	}

	close(): void {
		if (this.statsTimer) clearInterval(this.statsTimer);
		this.statsTimer = null;
		this.mic?.getTracks().forEach((t) => t.stop());
		this.mic = null;
		try {
			this.pc?.close();
		} catch {
			/* already closed */
		}
		this.pc = null;
		void this.ctx?.close();
		this.ctx = null;
		this.analyser = null;
		this.remoteAnalyser = null;
		this.phase = 'closed';
	}
}
