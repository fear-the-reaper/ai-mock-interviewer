import { describe, test, expect, vi, afterEach } from 'vitest';
import { AUDIO_REPORT_MS, RtcSession, type RtcDeps, type Signal } from './rtc';

class FakePeer {
	tracks: MediaStreamTrack[] = [];
	local: RTCSessionDescriptionInit | null = null;
	remote: RTCSessionDescriptionInit | null = null;
	ice: RTCIceCandidateInit[] = [];
	closed = false;
	connectionState = 'new';
	ontrack: ((e: RTCTrackEvent) => void) | null = null;
	onicecandidate: ((e: RTCPeerConnectionIceEvent) => void) | null = null;
	onconnectionstatechange: (() => void) | null = null;
	statsBytes = 0;
	statsPackets = 0;
	/** More getStats rows (transport, candidate pair, candidates, inbound audio). */
	extraStats: Record<string, unknown>[] = [];
	iceGatheringState = 'new';
	iceConnectionState = 'new';
	signalingState = 'stable';
	onicegatheringstatechange: (() => void) | null = null;
	oniceconnectionstatechange: (() => void) | null = null;
	onsignalingstatechange: (() => void) | null = null;
	addTrack(t: MediaStreamTrack) {
		this.tracks.push(t);
	}
	async createOffer() {
		return { type: 'offer' as const, sdp: 'v=0 offer' };
	}
	async setLocalDescription(d: RTCSessionDescriptionInit) {
		this.local = d;
	}
	async setRemoteDescription(d: RTCSessionDescriptionInit) {
		this.remote = d;
	}
	async addIceCandidate(c: RTCIceCandidateInit) {
		this.ice.push(c);
	}
	async getStats() {
		const rows = [
			{
				type: 'outbound-rtp',
				kind: 'audio',
				bytesSent: this.statsBytes,
				packetsSent: this.statsPackets
			},
			...this.extraStats
		];
		return { forEach: (fn: (r: unknown) => void) => rows.forEach(fn) };
	}
	close() {
		this.closed = true;
	}
	connect() {
		this.connectionState = 'connected';
		this.onconnectionstatechange?.();
	}
}

function deps(peer: FakePeer): RtcDeps & {
	stopped: number;
	constraints: MediaStreamConstraints[];
	tracks: { enabled: boolean }[];
	configs: RTCConfiguration[];
} {
	const d = {
		stopped: 0,
		constraints: [] as MediaStreamConstraints[],
		tracks: [] as { enabled: boolean }[],
		configs: [] as RTCConfiguration[],
		createPeer: (c: RTCConfiguration) => {
			d.configs.push(c);
			return peer as unknown as RTCPeerConnection;
		},
		getUserMedia: async (c: MediaStreamConstraints) => {
			d.constraints.push(c);
			const track = { kind: 'audio', enabled: true, stop: () => void d.stopped++ };
			d.tracks.push(track);
			return {
				getTracks: () => [track as unknown as MediaStreamTrack],
				getAudioTracks: () => [track as unknown as MediaStreamTrack]
			} as unknown as MediaStream;
		},
		createAudioContext: () => null
	};
	return d;
}

describe('RtcSession signaling', () => {
	test('openMic → offer sends the SDP, adds the mic track and trickles ICE', async () => {
		const peer = new FakePeer();
		const sent: Signal[] = [];
		const s = new RtcSession(deps(peer));
		await s.openMic();
		expect(s.phase).toBe('mic');
		const sdp = await s.offer((x) => sent.push(x), null, []);
		expect(sdp).toBe('v=0 offer');
		expect(peer.tracks).toHaveLength(1);
		expect(peer.local?.sdp).toBe('v=0 offer');
		expect(sent).toEqual([{ event: 'offer', sdp: 'v=0 offer' }]);
		expect(s.phase).toBe('offering');
		peer.onicecandidate?.({
			candidate: { toJSON: () => ({ candidate: 'cand-1' }) }
		} as unknown as RTCPeerConnectionIceEvent);
		expect(sent[1]).toEqual({ event: 'ice', candidate: { candidate: 'cand-1' } });
	});

	test('the peer is built with the ICE servers it is given (AMI-54), nothing hardcoded', async () => {
		const peer = new FakePeer();
		const d = deps(peer);
		const s = new RtcSession(d);
		await s.openMic();
		const servers = [{ urls: 'turn:turn.example.org:3478', username: 'u', credential: 'c' }];
		await s.offer(() => {}, null, servers);
		expect(d.configs).toEqual([{ iceServers: servers }]);
	});

	test('offer before openMic is an error', async () => {
		const s = new RtcSession(deps(new FakePeer()));
		await expect(s.offer(() => {}, null, [])).rejects.toThrow('openMic');
	});

	test('remote ICE before the answer is queued and applied after it', async () => {
		const peer = new FakePeer();
		const s = new RtcSession(deps(peer));
		await s.openMic();
		await s.offer(() => {}, null, []);
		await s.handleIce({ candidate: 'early' });
		expect(peer.ice).toEqual([]);
		await s.handleAnswer('v=0 answer');
		expect(peer.remote).toEqual({ type: 'answer', sdp: 'v=0 answer' });
		expect(peer.ice).toEqual([{ candidate: 'early' }]);
		await s.handleIce({ candidate: 'late' });
		expect(peer.ice).toEqual([{ candidate: 'early' }, { candidate: 'late' }]);
	});

	test('remote track goes to the audio element; connected state is tracked; close stops the mic', async () => {
		const peer = new FakePeer();
		const d = deps(peer);
		const log = vi.fn();
		const s = new RtcSession(d, log);
		await s.openMic();
		const audio = { srcObject: null } as unknown as HTMLAudioElement;
		await s.offer(() => {}, audio, []);
		const stream = {} as MediaStream;
		peer.ontrack?.({ streams: [stream] } as unknown as RTCTrackEvent);
		expect(audio.srcObject).toBe(stream);
		peer.connect();
		expect(s.phase).toBe('connected');
		expect(log).toHaveBeenCalledWith('[rtc] connection connected', 'info');
		s.close();
		expect(peer.closed).toBe(true);
		expect(d.stopped).toBe(1);
		expect(s.phase).toBe('closed');
	});

	test('sample() reports outbound RTP deltas per call and rms 0 without an analyser', async () => {
		const peer = new FakePeer();
		const s = new RtcSession(deps(peer));
		await s.openMic();
		await s.offer(() => {}, null, []);
		peer.statsBytes = 4000;
		peer.statsPackets = 50;
		expect(await s.sample()).toEqual({ rms: 0, frames: 50, bytes: 4000 });
		peer.statsBytes = 8100;
		peer.statsPackets = 100;
		expect(await s.sample()).toEqual({ rms: 0, frames: 50, bytes: 4100 });
	});
});

describe('RtcSession devices and mute', () => {
	test('openMic(deviceId) asks for that device and stops the previous stream', async () => {
		const d = deps(new FakePeer());
		const s = new RtcSession(d);
		await s.openMic();
		await s.openMic('mic-2');
		expect((d.constraints[0].audio as MediaTrackConstraints).deviceId).toBeUndefined();
		expect((d.constraints[1].audio as MediaTrackConstraints).deviceId).toEqual({ exact: 'mic-2' });
		expect((d.constraints[1].audio as MediaTrackConstraints).echoCancellation).toBe(true);
		expect(d.stopped).toBe(1);
		expect(s.phase).toBe('mic');
	});

	test('mute disables the track (still sent as silence) and survives a device switch', async () => {
		const d = deps(new FakePeer());
		const s = new RtcSession(d);
		await s.openMic();
		s.setMicEnabled(false);
		expect(d.tracks[0].enabled).toBe(false);
		expect(s.isMicEnabled).toBe(false);
		expect(s.micLevel()).toBe(0);
		await s.openMic('mic-2');
		expect(d.tracks[1].enabled).toBe(false);
		s.setMicEnabled(true);
		expect(d.tracks[1].enabled).toBe(true);
	});

	test('the peer gets only the microphone; no analyser means level 0', async () => {
		const peer = new FakePeer();
		const s = new RtcSession(deps(peer));
		await s.openMic();
		await s.offer(() => {}, null, []);
		expect(peer.tracks.map((t) => t.kind)).toEqual(['audio']);
		expect(s.remoteLevel()).toBe(0);
	});
});

describe('RtcSession log lines (AMI-56)', () => {
	afterEach(() => vi.useRealTimers());
	const cand = (type: string, protocol = 'udp') =>
		({
			candidate: { type, protocol, toJSON: () => ({ candidate: `c-${type}` }) }
		}) as unknown as RTCPeerConnectionIceEvent;

	test('ICE hosts, candidate types, state changes, the selected pair and audio bytes every 10 s', async () => {
		vi.useFakeTimers();
		const peer = new FakePeer();
		const lines: [string, string | undefined][] = [];
		const s = new RtcSession(deps(peer), (line, level) => lines.push([line, level]));
		const text = () => lines.map(([l]) => l).join('\n');
		await s.openMic();
		await s.offer(() => {}, null, [
			{ urls: 'stun:stun.l.google.com:19302' },
			{ urls: ['turn:turn.example.org:3478?transport=udp'], username: 'u1', credential: 'c-fake' }
		]);
		expect(text()).toContain(
			'[rtc] ICE servers: stun stun.l.google.com:19302, turn turn.example.org:3478'
		);
		expect(text()).not.toMatch(/u1|c-fake|transport=udp/);
		peer.iceGatheringState = 'gathering';
		peer.onicegatheringstatechange?.();
		peer.onicecandidate?.(cand('host'));
		peer.onicecandidate?.(cand('host'));
		peer.onicecandidate?.(cand('srflx'));
		peer.onicecandidate?.({ candidate: null } as unknown as RTCPeerConnectionIceEvent);
		expect(text()).toContain('[rtc] ice gathering gathering');
		expect(text()).toContain('[rtc] gathered 3 local candidate(s): host/udp 2, srflx/udp 1');
		peer.iceConnectionState = 'checking';
		peer.oniceconnectionstatechange?.();
		peer.signalingState = 'have-local-offer';
		peer.onsignalingstatechange?.();
		expect(text()).toContain('[rtc] ice connection checking');
		expect(text()).toContain('[rtc] signaling have-local-offer');
		peer.extraStats = [
			{ id: 'T1', type: 'transport', dtlsState: 'connected', selectedCandidatePairId: 'P1' },
			{
				id: 'P1',
				type: 'candidate-pair',
				localCandidateId: 'L1',
				remoteCandidateId: 'R1',
				currentRoundTripTime: 0.042
			},
			{ id: 'L1', type: 'local-candidate', candidateType: 'srflx', protocol: 'udp' },
			{ id: 'R1', type: 'remote-candidate', candidateType: 'host', protocol: 'udp' },
			{ id: 'IN', type: 'inbound-rtp', kind: 'audio', bytesReceived: 5000 }
		];
		peer.statsBytes = 4000;
		peer.connect();
		await vi.advanceTimersByTimeAsync(0);
		expect(text()).toContain('[rtc] connection connected');
		expect(text()).toContain(
			'[rtc] selected pair: local srflx/udp ↔ remote host/udp, rtt 42ms; dtls connected'
		);
		await vi.advanceTimersByTimeAsync(AUDIO_REPORT_MS);
		expect(text()).toContain('[rtc] audio sent 4000 bytes (+4000), received 5000 bytes (+5000)');
		// a leg that stops moving is a warning
		await vi.advanceTimersByTimeAsync(AUDIO_REPORT_MS);
		expect(lines.at(-1)).toEqual([
			'[rtc] audio sent 4000 bytes (+0), received 5000 bytes (+0)',
			'warn'
		]);
		s.close();
		const before = lines.length;
		await vi.advanceTimersByTimeAsync(AUDIO_REPORT_MS * 2);
		expect(lines.length).toBe(before); // the report stops with the call
	});

	test('getUserMedia: the constraints, then the error name and message', async () => {
		const peer = new FakePeer();
		const d = deps(peer);
		d.getUserMedia = async () => {
			throw Object.assign(new Error('Permission denied'), { name: 'NotAllowedError' });
		};
		const lines: [string, string | undefined][] = [];
		const s = new RtcSession(d, (line, level) => lines.push([line, level]));
		await expect(s.openMic()).rejects.toThrow('Permission denied');
		expect(lines[0][0]).toMatch(/^\[media\] getUserMedia audio, the default device/);
		expect(lines.at(-1)).toEqual([
			'[media] getUserMedia audio failed: NotAllowedError: Permission denied',
			'error'
		]);
	});
});

describe('RtcSession.hangUp (AMI-58)', () => {
	test('closes the peer but keeps the microphone, and a new offer works', async () => {
		const first = new FakePeer();
		const second = new FakePeer();
		const peers = [first, second];
		const d = deps(first);
		d.createPeer = () => peers.shift() as unknown as RTCPeerConnection;
		const s = new RtcSession(d);
		await s.openMic();
		await s.offer(() => {}, null, []);
		await s.handleIce({ candidate: 'stale' }); // queued before an answer
		s.hangUp();
		expect(first.closed).toBe(true);
		expect(d.stopped).toBe(0); // the mic track is still live
		expect(s.phase).toBe('mic');
		await s.offer(() => {}, null, []);
		await s.handleAnswer('v=0 answer');
		expect(second.remote).toEqual({ type: 'answer', sdp: 'v=0 answer' });
		expect(second.ice).toEqual([]); // nothing from the first attempt leaks into the second
	});
});
