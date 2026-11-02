import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { ServerEvent, CallSocketOptions } from '../ws';
import type { RoomServices } from './services';

const h = vi.hoisted(() => ({ goto: vi.fn() }));
vi.mock('$app/navigation', () => ({ goto: h.goto }));
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));
vi.mock('$app/env/public', () => ({
	PUBLIC_WS_URL: 'ws://localhost:8000/ws/call',
	PUBLIC_API_URL: 'http://localhost:8000',
	PUBLIC_SUPABASE_URL: 'http://localhost',
	PUBLIC_SUPABASE_ANON_KEY: 'test'
}));

import MeetingRoom from './MeetingRoom.svelte';
import { clientLog } from '../clientlog';

type FakeSocket = { opts: CallSocketOptions; sent: string[] };

function fakes(persona = 'Maya, a warm manager.') {
	const sockets: FakeSocket[] = [];
	const micEnabled: boolean[] = [];
	const resumed: number[] = [];
	const offers: RTCIceServer[][] = [];
	const calls = { openMic: 0, hangUp: 0 };
	const services: RoomServices = {
		createRtc: () => ({
			openMic: async () => void calls.openMic++,
			setMicEnabled: (on: boolean) => void micEnabled.push(on),
			micLevel: () => 0,
			remoteLevel: () => 0,
			resumeAudio: async () => void resumed.push(Date.now()),
			offer: async (_send, _remote, ice) => {
				offers.push(ice);
				return 'v=0';
			},
			handleAnswer: async () => {},
			handleIce: async () => {},
			sample: async () => ({ rms: 0, frames: 0, bytes: 0 }),
			hangUp: () => void calls.hangUp++,
			close: () => {}
		}),
		createSocket: (opts) => {
			const s: FakeSocket = { opts, sent: [] };
			sockets.push(s);
			if (autoOpen) queueMicrotask(() => opts.handlers.onOpen());
			return {
				send: () => true,
				end: () => (s.sent.push('end'), true),
				close: () => {}
			};
		},
		createCamera: () => ({
			open: async () => {
				throw new Error('no camera in tests');
			},
			close: () => {}
		}),
		listInputs: async () => ({
			mics: [{ id: 'm1', label: 'Headset' }],
			cameras: [],
			speakers: [{ id: 's1', label: 'Headphones' }]
		}),
		loadMeta: async () => ({
			title: 'General interview',
			persona,
			questionCount: 4,
			interviewId: 7
		}),
		accessToken: async () => 'tok',
		wsUrl: () => 'ws://x/ws/call',
		iceServers: async (log) => {
			log('[rtc] ICE servers from the backend: stun:stun.example.org');
			return [{ urls: 'stun:stun.example.org' }];
		}
	};
	return { services, sockets, micEnabled, resumed, offers, calls };
}

let f: ReturnType<typeof fakes>;
/** False: the fake socket never opens (AMI-55, an unreachable server). */
let autoOpen = true;
const emit = (e: ServerEvent) => f.sockets[0].opts.handlers.onEvent(e);
/** The second socket (after Try again). */
const emit2 = (e: ServerEvent) => f.sockets[1].opts.handlers.onEvent(e);

async function joined(debug = false) {
	render(MeetingRoom, {
		sessionId: 's-1',
		debug,
		reportPath: '/sessions/s-1/report',
		services: f.services
	});
	const start = await screen.findByTestId('start-button');
	await waitFor(() => expect((start as HTMLButtonElement).disabled).toBe(false));
	const before = screen.getByTestId('prejoin').textContent ?? '';
	expect(before).toContain('Check your mic and camera');
	expect(before).toContain('Maya will ask 4 questions');
	expect(screen.getByTestId('back-link').getAttribute('href')).toBe('/interviews/[id]');
	expect(f.sockets).toHaveLength(0); // nothing connects until Start
	await fireEvent.click(start);
	await waitFor(() => expect(f.sockets).toHaveLength(1));
	emit({ event: 'answer', sdp: 'v=0' });
}

const SWAP = 200; // the 170ms fade swap, plus a margin
const settle = () => new Promise((r) => setTimeout(r, SWAP));

describe('MeetingRoom', () => {
	beforeEach(() => {
		clientLog.reset();
		autoOpen = true;
		f = fakes();
		h.goto.mockReset();
	});

	test('Start resumes audio; the whole opening shows and holds through listening and thinking', async () => {
		await joined();
		expect(f.resumed.length).toBeGreaterThan(0); // the Start click lets the analysers run
		expect(f.sockets[0].opts.sessionId).toBe('s-1');
		expect(screen.getByTestId('room-title').textContent).toBe('General interview');
		emit({ event: 'state', state: 'thinking' });
		emit({
			event: 'say',
			text: "Hi, I'm Maya. Four questions today. A challenge?",
			kind: 'opening',
			redelivered: false
		});
		emit({ event: 'state', state: 'saying' });
		await waitFor(() =>
			expect(screen.getByTestId('question').textContent).toContain('Four questions today')
		);
		await waitFor(() =>
			expect(screen.getByTestId('interviewer-state').textContent).toBe('speaking')
		);
		expect(screen.getByTestId('persona-name').textContent).toBe('Maya');
		expect(screen.getByTestId('voice-bars').getAttribute('data-state')).toBe('speaking');

		const opening = "Hi, I'm Maya. Four questions today. A challenge?";
		emit({ event: 'state', state: 'listening' });
		await waitFor(() =>
			expect(screen.getByTestId('interviewer-state').textContent).toBe('listening')
		);
		// BUGS.md #17: the opening stays as it is (no fade, no shift to question 1 alone) through
		// listening, thinking and a flicker between them
		await tick();
		expect(screen.getByTestId('question').classList.contains('out')).toBe(false);
		expect(screen.getByTestId('question').textContent?.trim()).toBe(opening);
		emit({ event: 'state', state: 'thinking' });
		await tick();
		expect(screen.getByTestId('question').classList.contains('out')).toBe(false);
		await settle();
		expect(screen.getByTestId('question').textContent?.trim()).toBe(opening);
		expect(screen.getByTestId('question').classList.contains('out')).toBe(false);
		emit({ event: 'state', state: 'listening' });
		await tick();
		expect(screen.getByTestId('listening-hint').classList.contains('on')).toBe(true);
		// no question progress, no Done answering, no Recording pill, no captions
		expect(screen.getByTestId('room').textContent).not.toMatch(/Question \d of|Recording|Continue/);
		expect(screen.queryByTestId('done-answering')).toBeNull();
		expect(screen.queryByTestId('toggle-captions')).toBeNull();
		expect(screen.queryByTestId('log')).toBeNull(); // debug log only with ?debug=1
	});

	test('a follow-up replaces the question; a nudge does not; the hint keeps its space', async () => {
		await joined();
		emit({
			event: 'say',
			text: 'Tell me about a challenge.',
			kind: 'question',
			redelivered: false
		});
		emit({ event: 'state', state: 'saying' });
		await waitFor(() =>
			expect(screen.getByTestId('question').textContent?.trim()).toBe('Tell me about a challenge.')
		);
		const hint = screen.getByTestId('listening-hint');
		expect(hint.classList.contains('on')).toBe(false); // in the layout, just not shown
		emit({ event: 'state', state: 'listening' });
		emit({ event: 'say', text: 'Take your time.', kind: 'nudge', redelivered: false });
		await settle();
		expect(screen.getByTestId('question').textContent?.trim()).toBe('Tell me about a challenge.');
		emit({ event: 'state', state: 'thinking' });
		emit({
			event: 'say',
			text: 'What would you do differently?',
			kind: 'follow_up',
			redelivered: false
		});
		emit({ event: 'state', state: 'saying' });
		// fading out first, then swapped
		await tick();
		expect(screen.getByTestId('question').classList.contains('out')).toBe(true);
		await waitFor(() => {
			const q = screen.getByTestId('question');
			expect(q.textContent?.trim()).toBe('What would you do differently?');
			expect(q.classList.contains('out')).toBe(false);
		});
		// a re-delivered line with the same text does not fade again
		emit({
			event: 'say',
			text: 'What would you do differently?',
			kind: 'follow_up',
			redelivered: true
		});
		await tick();
		expect(screen.getByTestId('question').classList.contains('out')).toBe(false);
		expect(screen.getByTestId('question-card').textContent).not.toContain('a challenge');
	});

	test('BUGS.md #18: a titled persona is named in full, and the avatar shows the name’s letter', async () => {
		f = fakes(
			'Dr. Helen Okafor, a faculty interviewer who runs scenario stations. Calm and neutral.'
		);
		render(MeetingRoom, { sessionId: 's-1', reportPath: '/r', services: f.services });
		const start = await screen.findByTestId('start-button');
		await waitFor(() => expect((start as HTMLButtonElement).disabled).toBe(false));
		expect(screen.getByTestId('prejoin').textContent).toContain(
			'Dr. Helen Okafor will ask 4 questions'
		);
		expect(screen.getByTestId('headphones-note').textContent).toContain('Dr. Helen Okafor’s voice');
		await fireEvent.click(start);
		await waitFor(() => expect(f.sockets).toHaveLength(1));
		emit({ event: 'answer', sdp: 'v=0' });
		await waitFor(() =>
			expect(screen.getByTestId('question').textContent).toContain('Dr. Helen Okafor is joining…')
		);
		expect(screen.getByTestId('persona-name').textContent).toBe('Dr. Helen Okafor');
		expect(screen.getByTestId('interviewer').querySelector('.avatar')?.textContent).toBe('H');
		emit({ event: 'state', state: 'listening' });
		await waitFor(() =>
			expect(screen.getByTestId('listening-hint').textContent).toBe(
				'Dr. Helen Okafor replies when you stop speaking.'
			)
		);
	});

	test('AMI-56: the debug panel is the client log; actions and phases are logged under the session', async () => {
		clientLog.log('api', 'info', 'GET /api/sessions/s-1 200 31ms'); // from before the room
		await joined(true);
		expect(clientLog.sessionId).toBe('s-1');
		await fireEvent.click(screen.getByTestId('toggle-mic'));
		emit({ event: 'stage', stage: 'questions' });
		await waitFor(() => {
			const panel = screen.getByTestId('log').textContent ?? '';
			expect(panel).toContain('INFO  [api] GET /api/sessions/s-1 200 31ms');
			expect(panel).toContain('[room] start clicked (microphone on, camera off)');
			expect(panel).toContain('[room] phase idle→connecting');
			expect(panel).toContain('[room] microphone off (clicked)');
			expect(panel).toContain('[room] stage -→questions');
			expect(panel).toContain('[rtc] ICE servers from the backend: stun:stun.example.org');
		});
		cleanup();
		expect(clientLog.sessionId).toBeNull(); // leaving the room
		expect(clientLog.recent().at(-1)?.msg).toBe('room closed');
	});

	test('AMI-58: busy (4429) is a calm state, not an error; Try again rejoins the same session', async () => {
		await joined(true);
		await waitFor(() => expect(f.offers).toHaveLength(1)); // the first attempt got as far as the offer
		f.sockets[0].opts.handlers.onClose(4429, 'interviewer busy');
		const busy = await screen.findByTestId('busy-screen');
		expect(busy.textContent).toContain('Maya is in another interview right now.');
		expect(busy.textContent).toContain('Try again in a few minutes.');
		expect(screen.getByTestId('busy-back').getAttribute('href')).toBe('/interviews');
		// not an error: no alert, no error or ended wording, no red
		expect(busy.querySelector('[role="alert"], .error, .really')).toBeNull();
		expect(screen.queryByTestId('ended-screen')).toBeNull();
		expect(screen.queryByTestId('unreachable-screen')).toBeNull();
		expect(screen.getByTestId('log').textContent).toContain(
			'INFO  [ws] closed (4429): interviewer busy'
		);
		const micOpens = f.calls.openMic;

		await fireEvent.click(screen.getByTestId('busy-retry'));
		await waitFor(() => expect(f.sockets).toHaveLength(2));
		expect(f.sockets[1].opts.sessionId).toBe('s-1'); // the same session
		expect(f.calls.hangUp).toBe(1); // the old peer closed
		expect(f.calls.openMic).toBe(micOpens); // no new microphone prompt
		expect(screen.queryByTestId('busy-screen')).toBeNull();
		emit2({ event: 'answer', sdp: 'v=0' });
		await waitFor(() => expect(f.offers).toHaveLength(2));
		expect(screen.getByTestId('log').textContent).toContain(
			'[room] try again clicked (interviewer was busy)'
		);
	});

	test('AMI-55: a socket that closes before opening says so, with the close code in the log', async () => {
		autoOpen = false;
		render(MeetingRoom, {
			sessionId: 's-1',
			debug: true,
			reportPath: '/sessions/s-1/report',
			services: f.services
		});
		const start = await screen.findByTestId('start-button');
		await waitFor(() => expect((start as HTMLButtonElement).disabled).toBe(false));
		await fireEvent.click(start);
		await waitFor(() => expect(f.sockets).toHaveLength(1));
		f.sockets[0].opts.handlers.onClose(1006, '');
		const screenEl = await screen.findByTestId('unreachable-screen');
		expect(screenEl.textContent).toContain('Couldn’t connect to the interview server');
		expect(screen.queryByText(/is joining…/)).toBeNull();
		expect(screen.getByTestId('log').textContent).toContain(
			'[ws] could not connect to the interview server (close 1006)'
		);
		expect(f.offers).toEqual([]); // no peer was ever offered
	});

	test('AMI-54: the peer gets the backend’s ICE servers, and the debug log says which', async () => {
		await joined(true);
		await waitFor(() => expect(f.offers).toEqual([[{ urls: 'stun:stun.example.org' }]]));
		expect(screen.getByTestId('log').textContent).toContain(
			'[rtc] ICE servers from the backend: stun:stun.example.org'
		);
	});

	test('mic toggle mutes and says so; End interview asks first, then sends one end', async () => {
		await joined(true);
		emit({
			event: 'say',
			text: 'Tell me about a challenge.',
			kind: 'question',
			redelivered: false
		});
		await screen.findByText('Tell me about a challenge.');
		await fireEvent.click(screen.getByTestId('toggle-mic'));
		expect(f.micEnabled).toEqual([false]);
		expect(screen.getByTestId('mic-off-label').textContent).toBe('Mic off');
		await fireEvent.click(screen.getByTestId('end-button'));
		expect(screen.getByTestId('leave-confirm').textContent).toContain('End the interview?');
		expect(f.sockets[0].sent).toEqual([]);
		await fireEvent.click(screen.getByTestId('leave-confirm-button'));
		expect(f.sockets[0].sent).toEqual(['end']);
		await waitFor(() => expect(screen.getByTestId('end-button').textContent).toContain('Ending…'));
	});

	test('while the analysis runs the line says so; COMPLETE opens the report', async () => {
		await joined(true);
		emit({
			event: 'say',
			text: 'Thanks, that was the last question.',
			kind: 'closing',
			redelivered: false
		});
		emit({ event: 'stage', stage: 'feedback' });
		emit({ event: 'state', state: 'thinking' });
		await waitFor(() =>
			expect(screen.getByTestId('question').textContent?.trim()).toBe('Preparing your feedback…')
		);
		expect(screen.getByTestId('log').textContent).toContain('[room] stage');
		emit({ event: 'ended', status: 'COMPLETE' });
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/sessions/s-1/report'));
	});

	test('close 4422 shows the name-required screen', async () => {
		await joined();
		f.sockets[0].opts.handlers.onClose(4422, 'name required');
		expect((await screen.findByTestId('name-required-screen')).textContent).toContain(
			'Your name is required'
		);
	});
});
