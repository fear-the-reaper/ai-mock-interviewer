import { describe, test, expect } from 'vitest';
import { isLoopback, pagesEndpointProblem, secureEndpoint } from './endpoints';

describe('endpoints (AMI-54)', () => {
	test('loopback means the backend is on this machine', () => {
		for (const u of ['http://localhost:8000', 'ws://127.0.0.1:8000/ws/call', 'http://[::1]:8000'])
			expect(isLoopback(u), u).toBe(true);
		for (const u of ['https://ami.duckdns.org', 'http://192.168.1.20:8000', 'not a url'])
			expect(isLoopback(u), u).toBe(false);
	});

	test('an https page never calls http or ws', () => {
		expect(secureEndpoint('http://ami.duckdns.org', 'https:')).toBe('https://ami.duckdns.org');
		expect(secureEndpoint('ws://ami.duckdns.org/ws/call', 'https:')).toBe(
			'wss://ami.duckdns.org/ws/call'
		);
		expect(secureEndpoint('wss://ami.duckdns.org/ws/call', 'https:')).toBe(
			'wss://ami.duckdns.org/ws/call'
		);
		// local http pages keep their http and ws endpoints
		expect(secureEndpoint('http://localhost:8000', 'http:')).toBe('http://localhost:8000');
		expect(secureEndpoint('ws://localhost:8000/ws/call', undefined)).toBe(
			'ws://localhost:8000/ws/call'
		);
	});

	test('a Cloudflare Pages build needs public https and wss endpoints', () => {
		expect(pagesEndpointProblem('PUBLIC_API_URL', 'https://ami.duckdns.org', 'https:')).toBeNull();
		expect(
			pagesEndpointProblem('PUBLIC_WS_URL', 'wss://ami.duckdns.org/ws/call', 'wss:')
		).toBeNull();
		expect(pagesEndpointProblem('PUBLIC_API_URL', undefined, 'https:')).toMatch(/must be set/);
		expect(pagesEndpointProblem('PUBLIC_API_URL', 'ami.duckdns.org', 'https:')).toMatch(/full URL/);
		expect(pagesEndpointProblem('PUBLIC_API_URL', 'http://ami.duckdns.org', 'https:')).toMatch(
			/must start with https:\/\//
		);
		expect(pagesEndpointProblem('PUBLIC_WS_URL', 'ws://ami.duckdns.org/ws/call', 'wss:')).toMatch(
			/must start with wss:\/\//
		);
		expect(pagesEndpointProblem('PUBLIC_API_URL', 'https://localhost:8000', 'https:')).toMatch(
			/localhost/
		);
	});
});
