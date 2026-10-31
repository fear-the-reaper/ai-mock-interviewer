// Where the backend lives (AMI-54, AMI-55). Deployed, the browser talks only to its own origin:
// /api and /ws/call go through the Cloudflare edge (hooks.server.ts) to the backend. Local dev
// points PUBLIC_API_URL and PUBLIC_WS_URL at localhost. An https page never calls http or ws.
import { socketUrl } from './ws';

/** True for an address on this machine (dev: the frontend and backend share a host). */
export function isLoopback(url: string): boolean {
	try {
		const host = new URL(url).hostname;
		return (
			host === 'localhost' ||
			host.endsWith('.localhost') ||
			host === '[::1]' ||
			/^127(\.\d{1,3}){3}$/.test(host)
		);
	} catch {
		return false;
	}
}

/** The page's protocol in the browser; undefined during the build. */
export const pageProtocol = (): string | undefined =>
	typeof location === 'undefined' ? undefined : location.protocol;

/** On an https page, an http:// or ws:// endpoint becomes https:// or wss:// (the browser would
 *  block it otherwise). Pages builds refuse such values (pagesEndpointProblem); this guards
 *  any other https host. */
export function secureEndpoint(url: string, protocol: string | undefined): string {
	if (protocol !== 'https:') return url;
	if (url.startsWith('http://')) return 'https://' + url.slice('http://'.length);
	if (url.startsWith('ws://')) return 'wss://' + url.slice('ws://'.length);
	return url;
}

/** The REST base: '' when PUBLIC_API_URL is empty, so calls go to /api on this origin. */
export function apiBase(configured: string, protocol: string | undefined): string {
	return configured ? secureEndpoint(configured.replace(/\/+$/, ''), protocol) : '';
}

/** The call socket: PUBLIC_WS_URL when set (local dev), else /ws/call on this page's host. */
export function callSocketUrl(
	configured: string,
	page: { protocol: string; host: string } | undefined
): string {
	if (configured) return socketUrl(secureEndpoint(configured, page?.protocol));
	if (!page) return '/ws/call';
	return `${page.protocol === 'https:' ? 'wss' : 'ws'}://${page.host}/ws/call`;
}

/**
 * What's wrong with an endpoint for a Cloudflare Pages build, or null. Empty is right (same
 * origin, AMI-55); a value that is set must use `scheme` and not point at this machine. env.ts
 * throws it, so the build fails with the reason.
 */
export function pagesEndpointProblem(
	name: string,
	value: string | undefined,
	scheme: 'https:' | 'wss:'
): string | null {
	if (!value?.trim()) return null;
	let url: URL;
	try {
		url = new URL(value);
	} catch {
		return `${name} must be a full URL, such as ${scheme}//example.duckdns.org`;
	}
	if (url.protocol !== scheme)
		return `${name} must start with ${scheme}// on Cloudflare Pages: the site is https, and a browser blocks its ${scheme === 'https:' ? 'http' : 'ws'} calls`;
	if (isLoopback(value))
		return `${name} points at localhost; set the backend's public address for Cloudflare Pages`;
	return null;
}
