// Where the backend lives, and keeping an https page off http and ws (AMI-54). The deployed
// frontend is https (Cloudflare Pages) and the backend https/wss (DuckDNS + Caddy); a browser
// blocks an https page's http or ws calls as mixed content.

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

/**
 * What's wrong with an endpoint for a Cloudflare Pages build, or null: it must be set, use
 * `scheme`, and not point at this machine. env.ts throws it, so the build fails with the reason.
 */
export function pagesEndpointProblem(
	name: string,
	value: string | undefined,
	scheme: 'https:' | 'wss:'
): string | null {
	if (!value) return `${name} must be set for a Cloudflare Pages build (frontend/README.md)`;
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
