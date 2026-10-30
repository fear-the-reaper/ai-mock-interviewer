// SvelteKit 3 declares environment variables explicitly. Values come from frontend/.env
// (git-ignored) or the process environment; never hardcode them here (CLAUDE.md rule 1).
import { defineEnvVars } from '@sveltejs/kit/env';
import { pagesEndpointProblem } from './lib/endpoints';

const required = (name: string) => (value: string | undefined) => {
	if (!value) throw new Error(`${name} must be set (see frontend/.env.example)`);
	return value;
};
// Cloudflare Pages sets CF_PAGES=1 during its builds: there the backend must be the public
// https/wss address (no localhost default), or the build stops with the reason (AMI-54).
const onPages = () => Boolean(globalThis.process?.env?.CF_PAGES);
const endpoint =
	(name: string, fallback: string, scheme: 'https:' | 'wss:') => (value: string | undefined) => {
		if (onPages()) {
			const problem = pagesEndpointProblem(name, value, scheme);
			if (problem) throw new Error(problem);
		}
		return value || fallback;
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
		schema: endpoint('PUBLIC_API_URL', 'http://localhost:8000', 'https:'),
		description: 'Backend REST base URL'
	},
	PUBLIC_WS_URL: {
		public: true,
		static: true,
		schema: endpoint('PUBLIC_WS_URL', 'ws://localhost:8000/ws/call', 'wss:'),
		description: 'Backend interview WebSocket URL'
	}
});
