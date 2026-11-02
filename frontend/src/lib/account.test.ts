import { describe, test, expect } from 'vitest';
import type { SupabaseClient } from '@supabase/supabase-js';
import {
	ensureProfile,
	latestBirthDate,
	profileFromMetadata,
	isSignupDisabled,
	profileGateTarget,
	saveProfile,
	signupMetadata,
	splitFullName,
	validateProfile,
	validateSignup
} from './account';

const today = new Date('2026-10-24T12:00:00Z');
const good = {
	first_name: 'Hussain',
	last_name: 'Khan',
	date_of_birth: '1995-03-14',
	country: 'PK'
};

describe('validation (mirrors the profiles check constraints)', () => {
	test('a complete profile passes', () => {
		expect(validateProfile(good, today)).toEqual({});
		expect(validateSignup({ ...good, email: 'h@k.co', password: 'longenough' }, today)).toEqual({});
	});
	test('names 1–60 chars, DOB in the past and at least 13 years ago, a real country', () => {
		const e = validateProfile(
			{ first_name: ' ', last_name: 'x'.repeat(61), date_of_birth: '2015-01-01', country: 'XX' },
			today
		);
		expect(e.first_name).toMatch(/first name/);
		expect(e.last_name).toMatch(/60/);
		expect(e.date_of_birth).toMatch(/at least 13/);
		expect(e.country).toMatch(/country/);
		expect(latestBirthDate(today)).toBe('2013-10-24');
		expect(validateProfile({ ...good, date_of_birth: '2013-10-24' }, today)).toEqual({});
		expect(
			validateProfile({ ...good, date_of_birth: '2013-10-25' }, today).date_of_birth
		).toBeTruthy();
		expect(validateProfile({ ...good, date_of_birth: '' }, today).date_of_birth).toMatch(/Enter/);
		expect(validateProfile({ ...good, date_of_birth: '1850-01-01' }, today).date_of_birth).toMatch(
			/year/
		);
	});
	test('email and an 8-character password are required for sign-up', () => {
		const e = validateSignup({ ...good, email: 'nope', password: 'short' }, today);
		expect(e.email).toMatch(/valid email/);
		expect(e.password).toMatch(/8/);
	});
});

describe('metadata', () => {
	test('sign-up metadata carries first/last/full name and the profile fields, trimmed', () => {
		expect(signupMetadata({ ...good, first_name: ' Hussain ', last_name: ' Khan' })).toEqual({
			first_name: 'Hussain',
			last_name: 'Khan',
			full_name: 'Hussain Khan',
			date_of_birth: '1995-03-14',
			country: 'PK'
		});
	});
	test('a profile is recoverable from complete metadata only', () => {
		expect(profileFromMetadata(signupMetadata(good))).toEqual(good);
		expect(profileFromMetadata({ full_name: 'Hussain Khan' })).toBeNull();
		expect(profileFromMetadata(undefined)).toBeNull();
	});
	test('splitFullName for older accounts', () => {
		expect(splitFullName('Hussain Ali Khan')).toEqual({
			first_name: 'Hussain',
			last_name: 'Ali Khan'
		});
		expect(splitFullName('')).toEqual({ first_name: '', last_name: '' });
	});
});

describe('profile gate', () => {
	test('only "missing" redirects, and never from account pages', () => {
		expect(profileGateTarget('missing', '/interviews/new')).toBe(
			'/profile/complete?next=%2Finterviews%2Fnew'
		);
		for (const p of [
			'/login',
			'/signup/check-email',
			'/auth/confirmed',
			'/profile/complete',
			'/privacy',
			'/terms'
		])
			expect(profileGateTarget('missing', p)).toBeNull();
		for (const s of ['ok', 'created', 'unavailable', 'signed-out'] as const)
			expect(profileGateTarget(s, '/')).toBeNull();
	});
});

type Call = [string, ...unknown[]];
function fakeClient(opts: {
	user?: { id: string; user_metadata: Record<string, unknown> } | null;
	row?: unknown;
	selectError?: { code: string; message: string } | null;
	writeError?: { message: string } | null;
}) {
	const calls: Call[] = [];
	const client = {
		auth: {
			getUser: async () => ({ data: { user: opts.user ?? null } }),
			updateUser: async (u: unknown) => {
				calls.push(['updateUser', u]);
				return { error: null };
			},
			refreshSession: async () => {
				calls.push(['refreshSession']);
				return { error: null };
			}
		},
		from: (table: string) => ({
			select: () => ({
				eq: () => ({
					maybeSingle: async () => ({ data: opts.row ?? null, error: opts.selectError ?? null })
				})
			}),
			insert: async (v: unknown) => {
				calls.push(['insert', table, v]);
				return { error: opts.writeError ?? null };
			},
			upsert: async (v: unknown) => {
				calls.push(['upsert', table, v]);
				return { error: opts.writeError ?? null };
			}
		})
	};
	return { client: client as unknown as SupabaseClient, calls };
}

describe('ensureProfile', () => {
	const user = { id: 'u1', user_metadata: signupMetadata(good) };
	test('ok when the row exists; signed-out without a user', async () => {
		expect(await ensureProfile(fakeClient({ user, row: { id: 'u1' } }).client)).toBe('ok');
		expect(await ensureProfile(fakeClient({ user: null }).client)).toBe('signed-out');
	});
	test('creates the row from sign-up metadata after email confirmation', async () => {
		const { client, calls } = fakeClient({ user });
		expect(await ensureProfile(client)).toBe('created');
		expect(calls).toEqual([['insert', 'profiles', { id: 'u1', ...good }]]);
	});
	test('missing when metadata is incomplete (older account); unavailable when the table is not there', async () => {
		expect(
			await ensureProfile(
				fakeClient({ user: { id: 'u1', user_metadata: { full_name: 'A B' } } }).client
			)
		).toBe('missing');
		expect(
			await ensureProfile(
				fakeClient({ user, selectError: { code: 'PGRST205', message: 'no table' } }).client
			)
		).toBe('unavailable');
	});
});

describe('saveProfile', () => {
	test('writes the row, then the metadata, then refreshes the token', async () => {
		const { client, calls } = fakeClient({ user: { id: 'u1', user_metadata: {} } });
		await saveProfile(client, { ...good, first_name: ' Hussain ' });
		expect(calls.map((c) => c[0])).toEqual(['upsert', 'updateUser', 'refreshSession']);
		expect(calls[0][2]).toEqual({ id: 'u1', ...good });
		expect(calls[1][1]).toEqual({ data: signupMetadata(good) });
	});
	test('surfaces a write error', async () => {
		const { client } = fakeClient({
			user: { id: 'u1', user_metadata: {} },
			writeError: { message: 'denied' }
		});
		await expect(saveProfile(client, good)).rejects.toThrow('denied');
	});
});

describe('invite-only sign-up (AMI-54)', () => {
	test('Supabase’s “sign-ups are off” answers are recognised', () => {
		expect(isSignupDisabled({ code: 'signup_disabled', message: 'x' })).toBe(true);
		expect(isSignupDisabled({ code: 'email_provider_disabled', message: 'x' })).toBe(true);
		expect(isSignupDisabled({ message: 'Signups not allowed for this instance' })).toBe(true);
		expect(isSignupDisabled({ message: 'Email signups are disabled' })).toBe(true);
		expect(
			isSignupDisabled({ code: 'user_already_exists', message: 'User already registered' })
		).toBe(false);
		expect(isSignupDisabled(null)).toBe(false);
	});
});
