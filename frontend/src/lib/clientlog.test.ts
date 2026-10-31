import { describe, test, expect, vi, afterEach } from 'vitest';
import {
	BUFFER_MAX_BYTES,
	BUFFER_MAX_LINES,
	ClientLog,
	FLUSH_MS,
	URGENT_GAP_MS,
	redact,
	routeLine,
	startClientLog,
	type SendResult
} from './clientlog';

type Sent = { url: string; body: Record<string, unknown>; token: string | null };

function make(over: { status?: number; retryAfter?: number | null; beacon?: boolean } = {}) {
	const posts: Sent[] = [];
	const beacons: string[] = [];
	const keepalives: string[] = [];
	const reply = { status: over.status ?? 204, retryAfter: over.retryAfter ?? null };
	const transport = {
		post: vi.fn(async (url: string, body: string, token: string | null): Promise<SendResult> => {
			posts.push({ url, body: JSON.parse(body), token });
			return reply;
		}),
		beacon: vi.fn((_url: string, body: string) => {
			beacons.push(body);
			return over.beacon ?? true;
		}),
		keepalive: vi.fn((_url: string, body: string) => void keepalives.push(body))
	};
	const log = new ClientLog({
		url: () => '/api/client-logs',
		transport,
		now: () => Date.now(),
		sinceLoad: () => 1234,
		pageId: 'page-1'
	});
	return { log, transport, posts, beacons, keepalives, reply };
}
const linesOf = (s: Sent) => s.body.lines as { area: string; level: string; msg: string }[];

afterEach(() => vi.useRealTimers());

describe('client log (AMI-56)', () => {
	test('every 10 s the buffer goes to /api/client-logs, with the JWT in the header', async () => {
		vi.useFakeTimers();
		const { log, posts } = make();
		log.setToken('fake-jwt');
		log.setSession('s-1');
		log.setRoute('/sessions/s-1/room?debug=1');
		log.log('ws', 'info', 'open after 182ms');
		log.start();
		await vi.advanceTimersByTimeAsync(FLUSH_MS - 1);
		expect(posts).toHaveLength(0);
		await vi.advanceTimersByTimeAsync(1);
		expect(posts).toHaveLength(1);
		expect(posts[0].url).toBe('/api/client-logs');
		expect(posts[0].token).toBe('fake-jwt');
		expect(posts[0].body).toMatchObject({
			page_id: 'page-1',
			session_id: 's-1',
			route: '/sessions/s-1/room'
		});
		expect(posts[0].body.token).toBeUndefined(); // the header carries it
		expect(linesOf(posts[0])).toEqual([
			{ t: expect.any(String), ms: 1234, area: 'ws', level: 'info', msg: 'open after 182ms' }
		]);
		expect(log.unsent).toBe(0);
		log.stop();
	});

	test('nothing is sent before start()', async () => {
		const { log, transport } = make();
		log.log('page', 'error', 'boom');
		await log.flush();
		log.flushOnHide();
		expect(transport.post).not.toHaveBeenCalled();
		expect(transport.beacon).not.toHaveBeenCalled();
	});

	test('a warning or error flushes early, at most once per 5 s', async () => {
		vi.useFakeTimers();
		const { log, posts } = make();
		log.start();
		log.log('ws', 'warn', 'closed code=1006');
		await vi.advanceTimersByTimeAsync(250);
		expect(posts).toHaveLength(1);
		log.log('rtc', 'error', 'connection failed');
		await vi.advanceTimersByTimeAsync(1000);
		expect(posts).toHaveLength(1); // too soon after the last one
		await vi.advanceTimersByTimeAsync(URGENT_GAP_MS);
		expect(posts).toHaveLength(2);
		expect(linesOf(posts[1])[0].msg).toBe('connection failed');
		log.stop();
	});

	test('leaving the page: a beacon with the token in the body; refused, a keepalive fetch', () => {
		const ok = make();
		ok.log.start();
		ok.log.setToken('fake-jwt');
		ok.log.log('room', 'info', 'room closed');
		ok.log.flushOnHide();
		expect(JSON.parse(ok.beacons[0])).toMatchObject({ page_id: 'page-1', token: 'fake-jwt' });
		expect(ok.keepalives).toHaveLength(0);
		ok.log.stop();

		const refused = make({ beacon: false });
		refused.log.start();
		refused.log.log('room', 'info', 'room closed');
		refused.log.flushOnHide();
		expect(refused.keepalives).toEqual(refused.beacons); // same body, by fetch keepalive
		expect(JSON.parse(refused.keepalives[0]).lines[0].msg).toBe('room closed');
		refused.log.stop();
	});

	test('the buffer keeps at most 2,000 lines and 256 KB; what was dropped is reported', async () => {
		const { log, posts } = make();
		for (let i = 0; i < BUFFER_MAX_LINES + 50; i++) log.log('media', 'debug', `audio line ${i}`);
		expect(log.unsent).toBe(BUFFER_MAX_LINES);
		const big = 'x'.repeat(1900);
		const byBytes = make();
		for (let i = 0; i < 400; i++) byBytes.log.log('page', 'debug', big);
		expect(byBytes.log.unsent).toBeLessThan(400);
		expect(byBytes.log.unsent * 1900).toBeLessThanOrEqual(BUFFER_MAX_BYTES);
		log.start();
		log.setToken('fake-jwt');
		await log.flush();
		const first = linesOf(posts[0]);
		expect(first[0]).toMatchObject({
			area: 'page',
			level: 'warn',
			msg: 'dropped 50 lines: the log buffer was full'
		});
		expect(first[1].msg).toBe('audio line 50'); // the oldest went first
		log.stop();
	});

	test('a request stays under the server’s limits: 500 lines signed in, 100 anonymous', async () => {
		const anon = make();
		anon.log.start();
		for (let i = 0; i < 250; i++) anon.log.log('api', 'info', `GET /api/x ${i}`);
		await anon.log.flush();
		expect(linesOf(anon.posts[0])).toHaveLength(100);
		expect(anon.log.unsent).toBe(150);
		anon.log.stop();
		const signed = make();
		signed.log.start();
		signed.log.setToken('fake-jwt');
		for (let i = 0; i < 700; i++) signed.log.log('api', 'info', `GET /api/x ${i}`);
		await signed.log.flush();
		expect(linesOf(signed.posts[0])).toHaveLength(500);
		signed.log.stop();
	});

	test('429 waits for Retry-After and keeps the lines; 413 drops them; a network error retries later', async () => {
		vi.useFakeTimers();
		const limited = make({ status: 429, retryAfter: 30 });
		limited.log.start();
		limited.log.log('ws', 'info', 'one');
		await limited.log.flush();
		expect(limited.log.unsent).toBe(1);
		limited.reply.status = 204;
		await vi.advanceTimersByTimeAsync(20_000); // two regular ticks, both still blocked
		expect(limited.posts).toHaveLength(1);
		await vi.advanceTimersByTimeAsync(10_000);
		expect(limited.posts).toHaveLength(2);
		expect(limited.log.unsent).toBe(0);
		limited.log.stop();

		const tooBig = make({ status: 413 });
		tooBig.log.start();
		tooBig.log.log('ws', 'info', 'one');
		await tooBig.log.flush();
		expect(tooBig.log.unsent).toBe(0);
		tooBig.log.stop();

		const offline = make();
		offline.transport.post.mockRejectedValueOnce(new TypeError('Failed to fetch'));
		offline.log.start();
		offline.log.log('ws', 'info', 'one');
		await offline.log.flush();
		expect(offline.log.unsent).toBe(1);
		await vi.advanceTimersByTimeAsync(FLUSH_MS * 2);
		expect(offline.log.unsent).toBe(0);
		offline.log.stop();
	});

	test('redaction: a token, password, email or SDP never leaves the page', async () => {
		const jwt = 'eyJhbGciOiJIUzI1.eyJzdWIiOiJ1MSJ9.c2lnbmF0dXJl';
		const { log, posts, beacons } = make();
		log.start();
		log.log('api', 'warn', `GET /api/x 401: Authorization: Bearer ${jwt}`);
		log.log('page', 'error', `uncaught at https://x/#access_token=${jwt}&refresh_token=rt-fake`);
		log.log(
			'auth',
			'info',
			'body {"password":"hunter2-fake","token":"tk-fake"} for sam@example.com'
		);
		log.log(
			'rtc',
			'debug',
			'v=0\r\no=- 1 2 IN IP4 10.0.0.1\r\na=candidate:1 1 udp 2 10.0.0.1 5000 typ host'
		);
		log.log('api', 'info', 'apikey=sb_publishable_abc123 and sb_secret_xyz789');
		await log.flush();
		log.log('room', 'info', `one more ${jwt}`);
		log.flushOnHide();
		const sent = JSON.stringify(posts) + beacons.join('');
		for (const secret of [
			jwt,
			'rt-fake',
			'hunter2-fake',
			'tk-fake',
			'sam@example.com',
			'10.0.0.1',
			'sb_secret_xyz789',
			'sb_publishable_abc123'
		])
			expect(sent, secret).not.toContain(secret);
		expect(redact('Bearer abc.def')).toBe('Bearer [redacted]');
		log.stop();
	});

	test('room lines are filed by area; the interviewer’s line is clipped', () => {
		expect(routeLine('[ws] could not connect to the interview server (close 1006)')).toEqual({
			area: 'ws',
			msg: 'could not connect to the interview server (close 1006)',
			level: 'error'
		});
		expect(routeLine('[state] listening→thinking')).toEqual({
			area: 'room',
			msg: 'state listening→thinking',
			level: 'info'
		});
		const say = routeLine(`[say] question: "${'a'.repeat(200)}"`);
		expect(say.area).toBe('room');
		expect(say.msg.length).toBeLessThan(110);
		expect(routeLine('[audio] received user audio: 50 frames').level).toBe('debug');
		expect(routeLine('[mic] silent (rms < 0.002 for 5 s; is the mic muted?)')).toMatchObject({
			area: 'media',
			level: 'warn'
		});
		expect(routeLine('[error] Microphone blocked')).toMatchObject({ area: 'room', level: 'error' });
	});

	test('startClientLog: page facts, uncaught errors, and a beacon on pagehide', () => {
		const { log, beacons } = make();
		const stop = startClientLog(log);
		const msgs = () => log.recent().map((l) => `[${l.area}] ${l.level} ${l.msg}`);
		expect(msgs().some((m) => m.startsWith('[page] info user agent '))).toBe(true);
		expect(msgs().some((m) => /\[page\] info platform .*screen .*language/.test(m))).toBe(true);
		dispatchEvent(new ErrorEvent('error', { message: 'boom', error: new Error('boom') }));
		expect(msgs().some((m) => m.startsWith('[page] error uncaught Error: boom'))).toBe(true);
		dispatchEvent(new Event('offline'));
		expect(msgs()).toContain('[page] warn offline');
		dispatchEvent(new Event('pagehide'));
		expect(beacons).toHaveLength(1);
		expect(JSON.parse(beacons[0]).lines.length).toBeGreaterThan(3);
		stop();
	});
});
