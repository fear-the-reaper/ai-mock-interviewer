// SvelteKit 3 declares environment variables explicitly. Values come from frontend/.env
// (git-ignored) or the process environment; never hardcode them here (CLAUDE.md rule 1).
import { defineEnvVars } from '@sveltejs/kit/env';

const required = (name: string) => (value: string | undefined) => {
	if (!value) throw new Error(`${name} must be set (see frontend/.env.example)`);
	return value;
};
const withDefault = (fallback: string) => (value: string | undefined) => value || fallback;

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
		schema: withDefault('http://localhost:8000'),
		description: 'Backend REST base URL'
	},
	PUBLIC_WS_URL: {
		public: true,
		static: true,
		schema: withDefault('ws://localhost:8000/ws/call'),
		description: 'Backend interview WebSocket URL'
	}
});
