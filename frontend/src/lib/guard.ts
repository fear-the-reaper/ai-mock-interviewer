import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { supabase } from './supabase';

/** Sends signed-out users to /login?next=<current path>; resolves true when signed in. */
export async function requireAuth(next: string): Promise<boolean> {
	const { data } = await supabase().auth.getSession();
	if (data.session) return true;
	const target = `${resolve('/login')}?next=${encodeURIComponent(next)}`;
	// The path is resolve()d above; only a query string is appended.
	// eslint-disable-next-line svelte/no-navigation-without-resolve
	await goto(target);
	return false;
}
