// Runs on the Cloudflare edge before SvelteKit's routing (AMI-55): /api/* and /ws/call go to the
// backend at BACKEND_ORIGIN, so the browser only ever talks to the Pages origin. Logs carry the
// method and path only, never headers, tokens, query strings or bodies.
import type { Handle } from '@sveltejs/kit/hooks';
import { BACKEND_ORIGIN } from '$app/env/private';
import { forwardRequest, isProxied, upstreamUrl } from './lib/server/proxy';

let warned = false;

export const handle: Handle = async ({ event, resolve }) => {
	if (!isProxied(event.url.pathname)) return resolve(event);
	if (!BACKEND_ORIGIN) {
		if (!warned) {
			warned = true;
			console.error('[edge] BACKEND_ORIGIN is not set: /api and /ws/call cannot be forwarded');
		}
		return Response.json({ detail: 'The interview server is not configured.' }, { status: 503 });
	}
	try {
		return await forwardRequest(event.request, upstreamUrl(event.url, BACKEND_ORIGIN));
	} catch {
		console.error(
			`[edge] could not reach the backend for ${event.request.method} ${event.url.pathname}`
		);
		return Response.json({ detail: 'The interview server could not be reached.' }, { status: 502 });
	}
};
