// @vitest-environment node
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { forwardRequest, isProxied, upstreamUrl } from './lib/server/proxy';

const env = vi.hoisted(() => ({
	BACKEND_ORIGIN: 'https://ami-backend.example.org' as string | undefined
}));
vi.mock('$app/env/private', () => ({
	get BACKEND_ORIGIN() {
		return env.BACKEND_ORIGIN;
	}
}));

const PAGES = 'https://ami.pages.dev';

describe('the edge proxy (AMI-55)', () => {
	test('only /api and /ws/call are forwarded', () => {
		for (const p of ['/api', '/api/sessions/1/report', '/ws/call'])
			expect(isProxied(p), p).toBe(true);
		for (const p of ['/', '/login', '/apiary', '/ws/dev', '/ws/call/x', '/_app/version.json'])
			expect(isProxied(p), p).toBe(false);
		expect(upstreamUrl(new URL(`${PAGES}/api/questions?tag=a%20b`), 'https://b.example')).toBe(
			'https://b.example/api/questions?tag=a%20b'
		);
	});

	test('/api: method, body, query and headers pass through, with the client address', async () => {
		const seen: Request[] = [];
		const reply = new Response('{"ok":true}', { status: 201 });
		const request = new Request(`${PAGES}/api/sessions?x=1`, {
			method: 'POST',
			body: '{"interview_id":7}',
			headers: {
				authorization: 'Bearer fake-jwt',
				'content-type': 'application/json',
				'cf-connecting-ip': '203.0.113.9',
				host: 'ami.pages.dev'
			}
		});
		const res = await forwardRequest(request, 'https://b.example/api/sessions?x=1', async (r) => {
			seen.push(r);
			return reply;
		});
		expect(res).toBe(reply); // the backend's answer, as it is
		const sent = seen[0];
		expect(sent.url).toBe('https://b.example/api/sessions?x=1');
		expect(sent.method).toBe('POST');
		expect(await sent.text()).toBe('{"interview_id":7}');
		expect(sent.headers.get('authorization')).toBe('Bearer fake-jwt');
		expect(sent.headers.get('content-type')).toBe('application/json');
		expect(sent.headers.get('x-forwarded-for')).toBe('203.0.113.9');
		expect(sent.headers.get('host')).toBeNull(); // the upstream URL decides
	});

	test('a WebSocket upgrade goes through with its headers, and the 101 comes back untouched', async () => {
		const upgraded = { status: 101, webSocket: { accept() {} } } as unknown as Response;
		let sent: Request | null = null;
		const res = await forwardRequest(
			new Request(`${PAGES}/ws/call`, {
				headers: {
					upgrade: 'websocket',
					connection: 'Upgrade',
					'sec-websocket-key': 'dGhlIHNhbXBsZQ==',
					'sec-websocket-version': '13',
					'sec-websocket-protocol': 'p1'
				}
			}),
			'https://b.example/ws/call',
			async (r) => {
				sent = r;
				return upgraded;
			}
		);
		expect(res).toBe(upgraded);
		const s = sent as unknown as Request;
		expect(s.url).toBe('https://b.example/ws/call');
		expect(s.method).toBe('GET');
		expect(s.headers.get('upgrade')).toBe('websocket');
		expect(s.headers.get('sec-websocket-key')).toBe('dGhlIHNhbXBsZQ==');
		expect(s.headers.get('sec-websocket-version')).toBe('13');
		expect(s.headers.get('sec-websocket-protocol')).toBe('p1');
	});
});

describe('hooks.server handle', () => {
	beforeEach(() => {
		env.BACKEND_ORIGIN = 'https://ami-backend.example.org';
		vi.restoreAllMocks();
	});

	const run = async (path: string) => {
		const { handle } = await import('./hooks.server');
		const url = new URL(PAGES + path);
		const resolve = vi.fn(async () => new Response('app'));
		const upstream = vi.spyOn(globalThis, 'fetch');
		upstream.mockClear(); // each request starts with no calls
		upstream.mockImplementation(async () => new Response('backend', { status: 200 }));
		const res = await handle({
			event: { url, request: new Request(url) } as never,
			resolve: resolve as never
		});
		return { res, resolve, upstream };
	};

	test('/api goes to BACKEND_ORIGIN; other paths are the app', async () => {
		const api = await run('/api/questions?tag=x');
		expect(await api.res.text()).toBe('backend');
		expect(api.resolve).not.toHaveBeenCalled();
		expect((api.upstream.mock.calls[0][0] as Request).url).toBe(
			'https://ami-backend.example.org/api/questions?tag=x'
		);
		const page = await run('/interviews');
		expect(await page.res.text()).toBe('app');
		expect(page.upstream).not.toHaveBeenCalled();
	});

	test('without BACKEND_ORIGIN, /api answers 503 instead of the app’s 404', async () => {
		env.BACKEND_ORIGIN = undefined;
		const err = vi.spyOn(console, 'error').mockImplementation(() => {});
		const { res, upstream } = await run('/api/questions');
		expect(res.status).toBe(503);
		expect(upstream).not.toHaveBeenCalled();
		expect(err.mock.calls.flat().join(' ')).toContain('BACKEND_ORIGIN is not set');
	});

	test('an unreachable backend is a 502, logged without the query', async () => {
		const { handle } = await import('./hooks.server');
		const err = vi.spyOn(console, 'error').mockImplementation(() => {});
		vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('network'));
		const url = new URL(`${PAGES}/api/sessions?token=t-fake`);
		const res = await handle({
			event: { url, request: new Request(url) } as never,
			resolve: vi.fn() as never
		});
		expect(res.status).toBe(502);
		const logged = err.mock.calls.flat().join(' ');
		expect(logged).toContain('GET /api/sessions');
		expect(logged).not.toContain('t-fake');
	});
});
