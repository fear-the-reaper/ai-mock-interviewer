import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import { PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY } from '$app/env/public';

let client: SupabaseClient | null = null;

/** Lazily created browser client; the session persists in localStorage. */
export function supabase(): SupabaseClient {
	if (!client) {
		client = createClient(PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY, {
			auth: { persistSession: true, autoRefreshToken: true }
		});
	}
	return client;
}

/** The current user's JWT, or null when signed out. */
export async function accessToken(): Promise<string | null> {
	const { data } = await supabase().auth.getSession();
	return data.session?.access_token ?? null;
}
