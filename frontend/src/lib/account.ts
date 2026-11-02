// Accounts (docs/wave10-product.md §1): sign-up fields, validation that mirrors the profiles
// table's check constraints, user metadata, and the profile row in `public.profiles`.
// The browser writes only the signed-in user's own row (RLS); no service key here.
import type { SupabaseClient } from '@supabase/supabase-js';
import { isCountryCode } from './countries';

export const NAME_MAX = 60;
export const MIN_AGE = 13;

export interface ProfileValues {
	first_name: string;
	last_name: string;
	/** ISO date, YYYY-MM-DD */
	date_of_birth: string;
	/** ISO 3166-1 alpha-2 */
	country: string;
}
export interface SignupValues extends ProfileValues {
	email: string;
	password: string;
}
export type FieldErrors = Partial<Record<keyof SignupValues, string>>;

/** The latest allowed date of birth (13 years before `today`), as YYYY-MM-DD. */
export function latestBirthDate(today: Date = new Date()): string {
	const d = new Date(Date.UTC(today.getFullYear() - MIN_AGE, today.getMonth(), today.getDate()));
	return d.toISOString().slice(0, 10);
}

export function validateProfile(v: ProfileValues, today: Date = new Date()): FieldErrors {
	const e: FieldErrors = {};
	for (const k of ['first_name', 'last_name'] as const) {
		const n = v[k].trim();
		const label = k === 'first_name' ? 'first name' : 'last name';
		if (!n) e[k] = `Enter your ${label}.`;
		else if (n.length > NAME_MAX) e[k] = `Keep your ${label} under ${NAME_MAX} characters.`;
	}
	if (!/^\d{4}-\d{2}-\d{2}$/.test(v.date_of_birth) || Number.isNaN(Date.parse(v.date_of_birth)))
		e.date_of_birth = 'Enter your date of birth.';
	else if (v.date_of_birth < '1900-01-01') e.date_of_birth = 'Check the year.';
	else if (v.date_of_birth > latestBirthDate(today))
		e.date_of_birth = `You need to be at least ${MIN_AGE} to use this.`;
	if (!isCountryCode(v.country)) e.country = 'Choose your country.';
	return e;
}

/** The app's password rule (sign-up and reset); Supabase's own minimum is at or below it. */
export const PASSWORD_MIN = 8;

export const isEmail = (v: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.trim());

export function validateSignup(v: SignupValues, today: Date = new Date()): FieldErrors {
	const e = validateProfile(v, today);
	if (!isEmail(v.email)) e.email = 'Enter a valid email address.';
	if (v.password.length < PASSWORD_MIN) e.password = `Use at least ${PASSWORD_MIN} characters.`;
	return e;
}

export const hasErrors = (e: FieldErrors) => Object.keys(e).length > 0;

/** Sign-up is invite-only until billing ships (AMI-54): Supabase has sign-ups turned off. */
export const INVITE_ONLY_MESSAGE = 'Sign-up is by invitation for now.';

/** Supabase's answer when sign-ups (or email sign-ups) are turned off for the project. */
export function isSignupDisabled(error: { code?: string; message?: string } | null): boolean {
	if (!error) return false;
	if (error.code === 'signup_disabled' || error.code === 'email_provider_disabled') return true;
	return /signups? not allowed|signups? (are )?disabled/i.test(error.message ?? '');
}

export function cleanProfile(v: ProfileValues): ProfileValues {
	return {
		first_name: v.first_name.trim(),
		last_name: v.last_name.trim(),
		date_of_birth: v.date_of_birth,
		country: v.country
	};
}

/** User metadata written at sign-up: the backend's name rule reads `full_name` from the token,
 *  the interviewer greets by `first_name`; the rest lets the profile row be created after
 *  email confirmation. */
export function signupMetadata(v: ProfileValues): Record<string, string> {
	const p = cleanProfile(v);
	return { ...p, full_name: `${p.first_name} ${p.last_name}` };
}

/** Profile values recoverable from user metadata, or null if any is missing or invalid. */
export function profileFromMetadata(
	meta: Record<string, unknown> | undefined
): ProfileValues | null {
	if (!meta) return null;
	const v = {
		first_name: String(meta.first_name ?? ''),
		last_name: String(meta.last_name ?? ''),
		date_of_birth: String(meta.date_of_birth ?? ''),
		country: String(meta.country ?? '')
	};
	return hasErrors(validateProfile(v)) ? null : v;
}

/** Best-effort split of an older account's `full_name` for the Complete-your-profile form. */
export function splitFullName(full: unknown): { first_name: string; last_name: string } {
	const parts = String(full ?? '')
		.trim()
		.split(/\s+/)
		.filter(Boolean);
	if (parts.length === 0) return { first_name: '', last_name: '' };
	return { first_name: parts[0], last_name: parts.slice(1).join(' ') };
}

export type ProfileStatus = 'ok' | 'created' | 'missing' | 'unavailable' | 'signed-out';

/** Where the profile gate sends a signed-in user, or null to stay. Account pages are exempt. */
export function profileGateTarget(status: ProfileStatus, pathname: string): string | null {
	if (status !== 'missing') return null;
	const exempt = [
		'/privacy',
		'/terms',
		'/login',
		'/signup',
		'/auth',
		'/profile/complete',
		'/forgot-password',
		'/reset-password'
	];
	if (exempt.some((p) => pathname === p || pathname.startsWith(p + '/'))) return null;
	return '/profile/complete?next=' + encodeURIComponent(pathname);
}

/**
 * Makes sure the signed-in user has a profile row. Creates it from user metadata when sign-up
 * stored everything (confirmation flow); returns 'missing' when the user must fill the form, and
 * 'unavailable' when the table doesn't exist yet so the app is never blocked by a pending
 * migration.
 */
export async function ensureProfile(client: SupabaseClient): Promise<ProfileStatus> {
	const { data: userData } = await client.auth.getUser();
	const user = userData?.user;
	if (!user) return 'signed-out';
	const found = await client.from('profiles').select('id').eq('id', user.id).maybeSingle();
	// Table not there yet (migration pending) or a transient error: never block the app on it.
	if (found.error) return 'unavailable';
	if (found.data) return 'ok';
	const fromMeta = profileFromMetadata(user.user_metadata);
	if (!fromMeta) return 'missing';
	const ins = await client.from('profiles').insert({ id: user.id, ...fromMeta });
	return ins.error ? 'missing' : 'created';
}

/** Saves the form (Complete your profile): the profile row, then the metadata, then a fresh
 *  token so `/ws/call` and `POST /sessions` see the name. Throws with a readable message. */
export async function saveProfile(client: SupabaseClient, values: ProfileValues): Promise<void> {
	const { data: userData } = await client.auth.getUser();
	const user = userData?.user;
	if (!user) throw new Error('You are signed out. Sign in again.');
	const p = cleanProfile(values);
	const up = await client.from('profiles').upsert({ id: user.id, ...p });
	if (up.error) throw new Error(up.error.message);
	const meta = await client.auth.updateUser({ data: signupMetadata(p) });
	if (meta.error) throw new Error(meta.error.message);
	const refreshed = await client.auth.refreshSession();
	if (refreshed.error) throw new Error(refreshed.error.message);
}
