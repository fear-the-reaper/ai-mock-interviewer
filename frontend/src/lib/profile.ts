// The candidate's display name, taken from Supabase user metadata (`full_name`) rather than from
// Live's transcript, which mishears names. The backend reads it from the verified JWT in /ws/call,
// so after changing it the session must be refreshed to put the new claim in the token.
import type { Session, SupabaseClient } from '@supabase/supabase-js';
import { supabase } from './supabase';

/** Matches the backend's limit for the dev room name (AMI-32: trimmed, 1–60 characters). */
export const NAME_MAX = 60;

/** `user_metadata.full_name` from a session, trimmed; '' when missing. */
export function fullNameOf(session: Session | null | undefined): string {
	const v = session?.user?.user_metadata?.full_name;
	return typeof v === 'string' ? v.trim() : '';
}

/** A user-facing problem with a name, or null when it is acceptable. */
export function nameProblem(name: string): string | null {
	const n = name.trim();
	if (!n) return 'Enter your full name.';
	if (n.length > NAME_MAX) return `Keep your name under ${NAME_MAX} characters.`;
	return null;
}

/** The signed-in user's full name, '' when not set or signed out. */
export async function currentFullName(client: SupabaseClient = supabase()): Promise<string> {
	const { data } = await client.auth.getSession();
	return fullNameOf(data.session);
}

/** Stores the name in user metadata and refreshes the session so the next JWT carries it. */
export async function saveFullName(
	name: string,
	client: SupabaseClient = supabase()
): Promise<void> {
	const full_name = name.trim();
	const updated = await client.auth.updateUser({ data: { full_name } });
	if (updated.error) throw new Error(updated.error.message);
	const refreshed = await client.auth.refreshSession();
	if (refreshed.error) throw new Error(refreshed.error.message);
}
