import { writable } from 'svelte/store';
import type { Session } from '@supabase/supabase-js';
import { supabase } from './supabase';
import { clientLog } from './clientlog';

/** The current Supabase session, null when signed out. */
export const session = writable<Session | null>(null);
/** True once the initial session lookup has finished. */
export const authReady = writable(false);

/** For the `[auth]` log: whether there is a token and when it expires, never the token. */
export function describeSession(s: Session | null, now = Date.now()): string {
	if (!s?.access_token) return 'token missing';
	if (!s.expires_at) return 'token present';
	const left = Math.round(s.expires_at - now / 1000);
	return `token present, expires ${new Date(s.expires_at * 1000).toISOString()} (in ${left}s)`;
}

/** Loads the session and follows auth changes; returns a cleanup function. */
export function startAuthListener(): () => void {
	const started = Date.now();
	supabase()
		.auth.getSession()
		.then(({ data }) => {
			clientLog.setToken(data.session?.access_token ?? null);
			clientLog.log(
				'auth',
				'info',
				`getSession ${Date.now() - started}ms: ${data.session ? 'signed in' : 'signed out'}, ${describeSession(data.session)}`
			);
			session.set(data.session);
			authReady.set(true);
		});
	const { data } = supabase().auth.onAuthStateChange((event, s) => {
		clientLog.setToken(s?.access_token ?? null);
		if (event !== 'INITIAL_SESSION')
			clientLog.log('auth', 'info', `${event}: ${describeSession(s)}`);
		session.set(s);
	});
	return () => data.subscription.unsubscribe();
}
