// SvelteKit 3 declares environment variables explicitly. Values come from frontend/.env
// (git-ignored) or the process environment; never hardcode them here (CLAUDE.md rule 1).
import { defineEnvVars } from '@sveltejs/kit/env';
import { pagesEndpointProblem } from './lib/endpoints';

const required = (name: string) => (value: string | undefined) => {
	if (!value) throw new Error(`${name} must be set (see frontend/.env.example)`);
	return value;
};
// The backend's endpoints. Empty (the deployed default, AMI-55) means same origin: the browser
// calls /api and wss://<this host>/ws/call, and hooks.server.ts forwards both to
// BACKEND_ORIGIN. Local dev sets the localhost addresses in frontend/.env. Cloudflare Pages sets
// CF_PAGES=1 during its builds: there a value that is set must be a public https/wss address,
// or the build stops with the reason.
const onPages = () => Boolean(globalThis.process?.env?.CF_PAGES);
const endpoint = (name: string, scheme: 'https:' | 'wss:') => (value: string | undefined) => {
	if (onPages()) {
		const problem = pagesEndpointProblem(name, value, scheme);
		if (problem) throw new Error(problem);
	}
	return value?.trim() ?? '';
};

export const variables = defineEnvVars({
	PUBLIC_SUPABASE_URL: {
		public: true,
		static: true,
		schema: required('PUBLIC_SUPABASE_URL'),
		description: 'Supabase project URL'
	},
	PUBLIC_SUPABASE_ANON_KEY: {
		public: true,
		static: true,
		schema: required('PUBLIC_SUPABASE_ANON_KEY'),
		description: 'Supabase anon (public) key'
	},
	PUBLIC_API_URL: {
		public: true,
		static: true,
		schema: endpoint('PUBLIC_API_URL', 'https:'),
		description: 'Backend REST base URL; empty for same origin (/api through the edge proxy)'
	},
	PUBLIC_WS_URL: {
		public: true,
		static: true,
		schema: endpoint('PUBLIC_WS_URL', 'wss:'),
		description: 'Interview WebSocket URL; empty for wss://<page host>/ws/call'
	},
	BACKEND_ORIGIN: {
		// server-side, read when the worker starts: where /api and /ws/call are forwarded (AMI-55)
		schema: (value: string | undefined) => value?.trim().replace(/\/+$/, '') || undefined,
		description: 'Backend origin the Cloudflare edge forwards /api and /ws/call to'
	}
});
