// Fakes for the dev room preview (/dev/room-preview): the real MeetingRoom driven by a scripted
// socket, a synthetic interviewer voice level and a canvas "camera". No network, no microphone.
import type { RoomServices } from './services';
import type { ServerEvent } from '../ws';

export type PreviewState =
	| 'listening'
	| 'thinking'
	| 'speaking'
	| 'followup'
	| 'feedback'
	| 'opening'
	| 'prejoin'
	| 'cancelled'
	| 'busy';

const FIRST = 'Tell me about a challenge you faced recently and how you handled it.';
const QUESTION =
	'Thanks. You mentioned moving the hospital modules to the cloud. Tell me about a challenge you faced there, and how you handled it.';
const FOLLOW_UP = 'What would you do differently if you ran that migration again?';
const OPENING = `Hi Hussain, I'm Maya, the hiring manager here. Today we have four questions on how you work, and I'll share quick feedback at the end. Let's begin. ${FIRST}`;

export function scriptFor(state: PreviewState): ServerEvent[] {
	const base: ServerEvent[] = [
		{ event: 'answer', sdp: 'v=0' },
		{ event: 'stage', stage: 'questions' },
		{ event: 'progress', position: state === 'opening' ? 1 : 2, total: 4 }
	];
	switch (state) {
		case 'opening':
			return [
				...base,
				{ event: 'say', text: OPENING, kind: 'opening', redelivered: false },
				{ event: 'state', state: 'saying' }
			];
		case 'followup':
			return [
				...base,
				{ event: 'say', text: QUESTION, kind: 'question', redelivered: false },
				{ event: 'say', text: FOLLOW_UP, kind: 'follow_up', redelivered: false },
				{ event: 'state', state: 'saying' }
			];
		case 'speaking':
			return [
				...base,
				{ event: 'say', text: QUESTION, kind: 'question', redelivered: false },
				{ event: 'state', state: 'saying' }
			];
		case 'thinking':
			return [
				...base,
				{ event: 'say', text: QUESTION, kind: 'question', redelivered: false },
				{ event: 'state', state: 'thinking' }
			];
		case 'cancelled':
			return [...base, { event: 'ended', status: 'CANCELLED' }];
		case 'feedback':
			return [
				...base,
				{ event: 'stage', stage: 'feedback' },
				{ event: 'state', state: 'thinking' }
			];
		default:
			return [
				...base,
				{ event: 'say', text: QUESTION, kind: 'question', redelivered: false },
				{ event: 'state', state: 'listening' }
			];
	}
}

/** A talking-voice-like envelope, 0..~0.3 RMS (what rtc.remoteLevel() returns for speech). */
export function syntheticVoice(t: number): number {
	const syllables = Math.max(0, Math.sin(t * 7.3)) * 0.7 + Math.max(0, Math.sin(t * 2.1 + 1)) * 0.3;
	const phrase = 0.55 + 0.45 * Math.sin(t * 0.9);
	return 0.3 * syllables * phrase;
}

function canvasCamera(): MediaStream {
	const c = document.createElement('canvas');
	c.width = 320;
	c.height = 240;
	const g = c.getContext('2d');
	const draw = () => {
		if (!g) return;
		g.fillStyle = '#2b302d';
		g.fillRect(0, 0, 320, 240);
		g.fillStyle = '#c9b8a6';
		g.beginPath();
		g.arc(160, 105, 42, 0, Math.PI * 2);
		g.fill();
		g.fillStyle = '#4d5a52';
		g.beginPath();
		g.ellipse(160, 230, 92, 70, 0, Math.PI, 0);
		g.fill();
	};
	draw();
	const timer = setInterval(draw, 500);
	const stream = c.captureStream(4);
	stream.getTracks().forEach((t) => t.addEventListener('ended', () => clearInterval(timer)));
	return stream;
}

export const PREVIEW_PERSONA =
	'Maya, a warm but direct hiring manager at a mid-size software company.';

export function previewServices(state: PreviewState, persona = PREVIEW_PERSONA): RoomServices {
	return {
		createRtc: () => ({
			openMic: async () => {},
			setMicEnabled: () => {},
			// a candidate's voice while listening, a steady hum otherwise
			micLevel: () =>
				state === 'listening' ? syntheticVoice(performance.now() / 1000 + 3) * 0.8 : 0.04,
			remoteLevel: () =>
				state === 'speaking' || state === 'opening' ? syntheticVoice(performance.now() / 1000) : 0,
			resumeAudio: async () => {},
			offer: async () => 'v=0',
			handleAnswer: async () => {},
			handleIce: async () => {},
			sample: async () => ({ rms: 0.02, frames: 50, bytes: 4000 }),
			hangUp: () => {},
			close: () => {}
		}),
		createSocket: (opts) => {
			queueMicrotask(() => {
				opts.handlers.onOpen();
				// the server at its interview cap (AMI-58) accepts, then closes with 4429
				if (state === 'busy') return opts.handlers.onClose(4429, 'interviewer busy');
				for (const e of scriptFor(state)) opts.handlers.onEvent(e);
			});
			return { send: () => true, end: () => true, close: () => {} };
		},
		createCamera: () => {
			let s: MediaStream | null = null;
			return {
				open: async () => (s = canvasCamera()),
				close: () => s?.getTracks().forEach((t) => t.stop())
			};
		},
		listInputs: async () => ({
			mics: [{ id: 'm', label: 'Headset microphone' }],
			cameras: [{ id: 'c', label: 'Integrated webcam' }],
			speakers: [{ id: 's', label: 'Headphones' }]
		}),
		loadMeta: async () => ({
			title: 'General interview',
			persona,
			questionCount: 4,
			interviewId: 1
		}),
		accessToken: async () => null,
		wsUrl: () => 'preview://room',
		iceServers: async () => []
	};
}
