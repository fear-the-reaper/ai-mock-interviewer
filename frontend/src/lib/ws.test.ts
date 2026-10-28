import { describe, test, expect, vi } from 'vitest';
import { CallSocket, parseServerEvent, socketUrl, type ServerEvent } from './ws';

class FakeSocket {
	readyState = 0;
	sent: string[] = [];
	closed: [number, string] | null = null;
	onopen: (() => void) | null = null;
	onmessage: ((m: MessageEvent) => void) | null = null;
	onclose: ((e: CloseEvent) => void) | null = null;
	onerror: (() => void) | null = null;
	constructor(public url: string) {}
	send(data: string) {
		this.sent.push(data);
	}
	close(code: number, reason: string) {
		this.readyState = 3;
		this.closed = [code, reason];
	}
	open() {
		this.readyState = 1;
		this.onopen?.();
	}
	receive(obj: unknown) {
		this.onmessage?.({ data: JSON.stringify(obj) } as MessageEvent);
	}
	drop(code: number) {
		this.readyState = 3;
		this.onclose?.({ code, reason: '' } as CloseEvent);
	}
}

function make(token: string | null) {
	let fake!: FakeSocket;
	const events: ServerEvent[] = [];
	const unknown: unknown[] = [];
	const onOpen = vi.fn();
	const onClose = vi.fn();
	const sock = new CallSocket({
		url: 'ws://x/ws/call',
		sessionId: 'iv-1',
		token,
		handlers: {
			onOpen,
			onEvent: (e) => events.push(e),
			onUnknown: (r) => unknown.push(r),
			onClose
		},
		factory: (u) => {
			fake = new FakeSocket(u);
			return fake as unknown as WebSocket;
		}
	});
	return { sock, fake, events, unknown, onOpen, onClose };
}

describe('CallSocket', () => {
	test('sends auth as the first frame when a token is given, then signals open', () => {
		const { fake, onOpen } = make('tok');
		fake.open();
		expect(JSON.parse(fake.sent[0])).toEqual({
			event: 'auth',
			session_id: 'iv-1',
			interview_id: 'iv-1',
			token: 'tok'
		});
		expect(onOpen).toHaveBeenCalledTimes(1);
	});

	test('sends no auth frame for the dev route (token null)', () => {
		const { fake, onOpen } = make(null);
		fake.open();
		expect(fake.sent).toEqual([]);
		expect(onOpen).toHaveBeenCalledTimes(1);
	});

	test('dispatches parsed events and routes unknown frames to onUnknown', () => {
		const { fake, events, unknown } = make(null);
		fake.open();
		fake.receive({ event: 'progress', position: 2, total: 5 });
		fake.receive({ event: 'state', state: 'saying' });
		fake.receive({ event: 'say', text: 'Hi.', kind: 'greeting', redelivered: false });
		fake.receive({ event: 'wat' });
		fake.receive({ event: 'progress', position: 'x' });
		expect(events).toEqual([
			{ event: 'progress', position: 2, total: 5 },
			{ event: 'state', state: 'saying' },
			{ event: 'say', text: 'Hi.', kind: 'greeting', redelivered: false }
		]);
		expect(unknown).toHaveLength(2);
	});

	test('end() sends the end frame only while open; close() closes with 1000', () => {
		const { sock, fake } = make(null);
		expect(sock.end()).toBe(false);
		fake.open();
		expect(sock.end()).toBe(true);
		expect(JSON.parse(fake.sent.at(-1)!)).toEqual({ event: 'end' });
		sock.close();
		expect(fake.closed).toEqual([1000, 'client']);
	});

	test('reports the close code (4401 on auth failure)', () => {
		const { fake, onClose } = make('bad');
		fake.open();
		fake.drop(4401);
		expect(onClose).toHaveBeenCalledWith(4401, '');
	});
});

describe('parseServerEvent', () => {
	test('validates every known event and rejects malformed ones', () => {
		expect(parseServerEvent({ event: 'answer', sdp: 'v=0' })).toEqual({
			event: 'answer',
			sdp: 'v=0'
		});
		expect(parseServerEvent({ event: 'ice', candidate: { candidate: 'c' } })).toEqual({
			event: 'ice',
			candidate: { candidate: 'c' }
		});
		expect(parseServerEvent({ event: 'inactivity_warning', seconds_left: 12.3 })).toEqual({
			event: 'inactivity_warning',
			seconds_left: 12.3
		});
		expect(parseServerEvent({ event: 'ended', status: 'COMPLETE' })).toEqual({
			event: 'ended',
			status: 'COMPLETE'
		});
		expect(parseServerEvent({ event: 'timings', decisions: 3 })).toEqual({
			event: 'timings',
			summary: { decisions: 3 }
		});
		expect(parseServerEvent({ event: 'ended', status: 'NOPE' })).toBeNull();
		expect(parseServerEvent({ event: 'state', state: 'dancing' })).toBeNull();
		expect(parseServerEvent('junk')).toBeNull();
	});
});

describe('socketUrl', () => {
	test('turns http(s) into ws(s) and leaves ws alone', () => {
		expect(socketUrl('http://localhost:8000/ws/dev')).toBe('ws://localhost:8000/ws/dev');
		expect(socketUrl('https://h/ws/call')).toBe('wss://h/ws/call');
		expect(socketUrl('ws://h/ws/call')).toBe('ws://h/ws/call');
	});
});

describe('stage events', () => {
	test('parses known stages and rejects unknown ones', async () => {
		const { parseServerEvent } = await import('./ws');
		expect(parseServerEvent({ event: 'stage', stage: 'intro' })).toEqual({
			event: 'stage',
			stage: 'intro'
		});
		expect(parseServerEvent({ event: 'stage', stage: 'feedback' })).toEqual({
			event: 'stage',
			stage: 'feedback'
		});
		expect(parseServerEvent({ event: 'stage', stage: 'lunch' })).toBeNull();
		expect(parseServerEvent({ event: 'say', text: 'Hi', kind: 'feedback' })).toMatchObject({
			kind: 'feedback'
		});
	});
});

describe('no done_answering', () => {
	test('the client never sends done_answering (the owner removed the button)', () => {
		const { sock, fake } = make(null);
		fake.open();
		expect('doneAnswering' in sock).toBe(false);
		expect(sock.end()).toBe(true);
		expect(fake.sent.map((f) => JSON.parse(f))).toEqual([{ event: 'end' }]);
	});
});
