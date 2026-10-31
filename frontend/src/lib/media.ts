// Local media for the pre-join screen and the self-view tile. The camera is preview only
// (docs/wave10-product.md §6.4): its stream is never added to the peer connection, sent or
// recorded. Browser calls are injectable for tests.

import { clientLog } from './clientlog';
export interface MediaDeps {
	getUserMedia: (c: MediaStreamConstraints) => Promise<MediaStream>;
	enumerateDevices: () => Promise<MediaDeviceInfo[]>;
}

export const browserMedia = (): MediaDeps => ({
	getUserMedia: (c) => navigator.mediaDevices.getUserMedia(c),
	enumerateDevices: () => navigator.mediaDevices.enumerateDevices()
});

export interface DeviceOption {
	id: string;
	label: string;
}

export interface DeviceLists {
	mics: DeviceOption[];
	cameras: DeviceOption[];
	/** Audio outputs; empty where the browser can't choose one (no setSinkId). */
	speakers: DeviceOption[];
}

/** Devices grouped for the pickers; unlabeled devices (no permission yet) get a numbered name. */
export async function listInputs(deps: MediaDeps = browserMedia()): Promise<DeviceLists> {
	const all = await deps.enumerateDevices();
	const pick = (kind: MediaDeviceKind, noun: string) =>
		all
			.filter((d) => d.kind === kind && d.deviceId)
			.map((d, i) => ({ id: d.deviceId, label: d.label || `${noun} ${i + 1}` }));
	const lists = {
		mics: pick('audioinput', 'Microphone'),
		cameras: pick('videoinput', 'Camera'),
		speakers: canPickSpeaker() ? pick('audiooutput', 'Speaker') : []
	};
	clientLog.log(
		'media',
		'info',
		`devices: ${lists.mics.length} microphone(s), ${lists.cameras.length} camera(s), ${lists.speakers.length} speaker(s)${canPickSpeaker() ? '' : ' (no speaker choice in this browser)'}`
	);
	return lists;
}

/** Chrome and Edge can route an <audio> element to a chosen output; Firefox and Safari can't. */
export const canPickSpeaker = (): boolean =>
	typeof HTMLMediaElement !== 'undefined' && 'setSinkId' in HTMLMediaElement.prototype;

/** Routes an element to a speaker where the browser allows it; silently does nothing elsewhere. */
export async function useSpeaker(
	el: HTMLMediaElement | null | undefined,
	id: string
): Promise<void> {
	const sink = el as (HTMLMediaElement & { setSinkId?: (id: string) => Promise<void> }) | null;
	if (!sink?.setSinkId || !id) return;
	try {
		await sink.setSinkId(id);
	} catch {
		/* the device went away or permission was refused: keep the default output */
	}
}

/** "Play a test sound": a short two-note chime on the chosen speaker. */
export async function playTestSound(speakerId: string): Promise<void> {
	const Ctx = globalThis.AudioContext;
	if (!Ctx) return;
	const ctx = new Ctx();
	const out = ctx.createMediaStreamDestination();
	const el = new Audio();
	el.srcObject = out.stream;
	await useSpeaker(el, speakerId);
	const t = ctx.currentTime;
	for (const [freq, at] of [
		[660, 0],
		[880, 0.18]
	] as const) {
		const osc = ctx.createOscillator();
		const gain = ctx.createGain();
		osc.frequency.value = freq;
		gain.gain.setValueAtTime(0.0001, t + at);
		gain.gain.exponentialRampToValueAtTime(0.2, t + at + 0.02);
		gain.gain.exponentialRampToValueAtTime(0.0001, t + at + 0.32);
		osc.connect(gain).connect(out);
		osc.start(t + at);
		osc.stop(t + at + 0.34);
	}
	await el.play().catch(() => {});
	setTimeout(() => {
		el.pause();
		void ctx.close();
	}, 700);
}

export const CAMERA_CONSTRAINTS = (deviceId?: string): MediaStreamConstraints => ({
	audio: false,
	video: {
		width: { ideal: 640 },
		height: { ideal: 360 },
		facingMode: 'user',
		...(deviceId ? { deviceId: { exact: deviceId } } : {})
	}
});

/** The candidate's own camera, for local display only. */
export class LocalCamera {
	stream: MediaStream | null = null;

	constructor(private readonly deps: MediaDeps = browserMedia()) {}

	async open(deviceId?: string): Promise<MediaStream> {
		this.close();
		clientLog.log(
			'media',
			'debug',
			`getUserMedia video, ${deviceId ? 'a chosen device' : 'the default device'}, facingMode user`
		);
		try {
			this.stream = await this.deps.getUserMedia(CAMERA_CONSTRAINTS(deviceId));
		} catch (e) {
			const err = e as { name?: string; message?: string };
			clientLog.log(
				'media',
				'warn',
				`getUserMedia video failed: ${err.name ?? 'Error'}: ${err.message ?? String(e)}`
			);
			throw e;
		}
		const s = this.stream.getVideoTracks?.()[0]?.getSettings?.();
		clientLog.log('media', 'info', `camera open${s?.width ? `: ${s.width}x${s.height}` : ''}`);
		return this.stream;
	}

	close(): void {
		this.stream?.getTracks().forEach((t) => t.stop());
		this.stream = null;
	}

	get isOn(): boolean {
		return !!this.stream;
	}
}
