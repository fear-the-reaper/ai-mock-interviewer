// The same-origin edge proxy (AMI-55, BUGS.md #20). Browsers on the deployed site talk only to
// the Pages origin; the Cloudflare worker forwards /api/* and /ws/call to the backend
// server-to-server. Real browsers couldn't open wss:// to the backend's own address directly.
// Never logs headers, tokens or bodies.

/** The paths forwarded to the backend; everything else is the SvelteKit app. */
export function isProxied(pathname: string): boolean {
	return pathname === '/ws/call' || pathname === '/api' || pathname.startsWith('/api/');
}

/** The backend URL for a proxied request: same path and query on `origin`. */
export function upstreamUrl(url: URL, origin: string): string {
	return origin + url.pathname + url.search;
}

/**
 * Forwards the request as it is: method, body, query and every header (`Authorization`,
 * `Sec-WebSocket-*`, `Upgrade`). Built with `new Request(upstream, request)`, so on Workers a
 * WebSocket upgrade comes back as a 101 carrying `webSocket`, and that response is returned
 * untouched. `X-Forwarded-For` is the client's address from `CF-Connecting-IP`; `Host` is left to
 * the upstream URL.
 */
export async function forwardRequest(
	request: Request,
	upstream: string,
	fetchFn: (r: Request) => Promise<Response> = (r) => fetch(r)
): Promise<Response> {
	const forwarded = new Request(upstream, request);
	const client = request.headers.get('cf-connecting-ip');
	if (client) forwarded.headers.set('x-forwarded-for', client);
	forwarded.headers.delete('host');
	return fetchFn(forwarded);
}
