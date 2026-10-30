import { describe, test, expect, vi } from 'vitest';
import { describeIce, GOOGLE_STUN, loadIceServers, parseIceServers } from './ice';

const TURN = {
	urls: ['turn:turn.example.org:3478?transport=udp'],
	username: 'u1',
	credential: 'c-fake'
};

describe('ICE config (AMI-54)', () => {
	test('the /api/rtc/config body: ice_servers, iceServers or a bare list', () => {
		const stun = { urls: 'stun:stun.l.google.com:19302' };
		expect(parseIceServers({ ice_servers: [stun, TURN] })).toEqual([stun, TURN]);
		expect(parseIceServers({ iceServers: [stun] })).toEqual([stun]);
		expect(parseIceServers([stun])).toEqual([stun]);
		expect(parseIceServers({ ice_servers: [] })).toEqual([]); // local: no servers is a valid answer
	});

	test('anything else is rejected whole', () => {
		for (const bad of [
			null,
			'stun:x',
			{},
			{ ice_servers: 'stun:x' },
			{ ice_servers: [{ urls: 'http://x' }] },
			{ ice_servers: [{ urls: [] }] },
			{ ice_servers: [{ urls: 'stun:x', username: 7 }] },
			{ ice_servers: [{ urls: 'stun:ok' }, { nope: true }] }
		])
			expect(parseIceServers(bad), JSON.stringify(bad)).toBeNull();
	});

	test('the log names the servers, never a username or credential', () => {
		const line = describeIce([GOOGLE_STUN[0], TURN]);
		expect(line).toBe(
			'stun:stun.l.google.com:19302, turn:turn.example.org:3478?transport=udp (with credentials)'
		);
		expect(line).not.toMatch(/u1|c-fake/);
		expect(describeIce([])).toBe('none');
	});

	test('the backend’s list is used and logged', async () => {
		const log = vi.fn();
		const fetch = vi.fn(async () => ({ ice_servers: [TURN] }));
		expect(await loadIceServers(fetch, { local: false, log })).toEqual([TURN]);
		expect(log).toHaveBeenCalledWith(
			'[rtc] ICE servers from the backend: turn:turn.example.org:3478?transport=udp (with credentials)'
		);
	});

	test('fallback: none locally, Google STUN in production, and the log says why', async () => {
		const log = vi.fn();
		const down = async () => {
			throw Object.assign(new Error('404: Not Found'), { status: 404 });
		};
		expect(await loadIceServers(down, { local: true, log })).toEqual([]);
		expect(log).toHaveBeenLastCalledWith(
			'[rtc] ICE config unavailable (HTTP 404); using no ICE servers (the backend is on this machine)'
		);
		expect(await loadIceServers(down, { local: false, log })).toEqual(GOOGLE_STUN);
		expect(log).toHaveBeenLastCalledWith(
			'[rtc] ICE config unavailable (HTTP 404); using Google STUN'
		);
		const offline = async () => {
			throw new TypeError('Failed to fetch');
		};
		await loadIceServers(offline, { local: false, log });
		expect(log).toHaveBeenLastCalledWith(
			'[rtc] ICE config unavailable (network error); using Google STUN'
		);
		await loadIceServers(async () => ({ hello: 1 }), { local: false, log });
		expect(log).toHaveBeenLastCalledWith('[rtc] ICE config not understood; using Google STUN');
	});

	test('a backend that never answers does not hold the call up', async () => {
		const log = vi.fn();
		const hang = () => new Promise<unknown>(() => {});
		expect(await loadIceServers(hang, { local: false, log, timeoutMs: 20 })).toEqual(GOOGLE_STUN);
		expect(log).toHaveBeenLastCalledWith(
			'[rtc] ICE config unavailable (timed out); using Google STUN'
		);
	});
});
