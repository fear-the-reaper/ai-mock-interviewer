import { writable } from 'svelte/store';
import type { Session } from '@supabase/supabase-js';
import { supabase } from './supabase';

/** The current Supabase session, null when signed out. */
export const session = writable<Session | null>(null);
/** True once the initial session lookup has finished. */
export const authReady = writable(false);

/** Loads the session and follows auth changes; returns a cleanup function. */
export function startAuthListener(): () => void {
	supabase()
		.auth.getSession()
		.then(({ data }) => {
			session.set(data.session);
			authReady.set(true);
		});
	const { data } = supabase().auth.onAuthStateChange((_event, s) => session.set(s));
	return () => data.subscription.unsubscribe();
}
