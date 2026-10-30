import { describe, test, expect, vi } from 'vitest';
import type { AuthChangeEvent, Session } from '@supabase/supabase-js';
import { profileGateTarget } from './account';
import {
	establishRecovery,
	forwardedAuthLink,
	linkPurpose,
	passwordProblem,
	readRecoveryLink,
	sendOutcome,
	updateFailure,
	type RecoveryAuth
} from './recovery';

const url = (s: string) => new URL(s, 'http://localhost');
const session = (id = 'u1') => ({ user: { id, email: 'a@b.co' } }) as unknown as Session;

function fakeAuth(over: Partial<Record<keyof RecoveryAuth, unknown>> = {}) {
	let listener: ((e: AuthChangeEvent, s: Session | null) => void) | null = null;
	const unsubscribe = vi.fn();
	const auth = {
		getSession: vi.fn(async () => ({ data: { session: null } })),
		exchangeCodeForSession: vi.fn(async () => ({
			data: { session: null },
			error: { status: 400 }
		})),
		verifyOtp: vi.fn(async () => ({ data: { session: null }, error: { status: 403 } })),
		onAuthStateChange: vi.fn((cb: typeof listener) => {
			listener = cb;
			return { data: { subscription: { unsubscribe } } };
		}),
		...over
	};
	return {
		auth: auth as unknown as RecoveryAuth,
		mocks: auth,
		unsubscribe,
		emit: (e: AuthChangeEvent, s: Session | null) => listener?.(e, s)
	};
}

describe('reset email', () => {
	test('only the rate limit has its own message; no answer reveals an account', () => {
		expect(sendOutcome(null)).toBe('sent');
		expect(sendOutcome({ status: 429 })).toBe('rate_limited');
		expect(sendOutcome({ status: 400, code: 'over_email_send_rate_limit' })).toBe('rate_limited');
		expect(sendOutcome({ status: 429, code: 'over_request_rate_limit' })).toBe('rate_limited');
		expect(sendOutcome({ status: 0 })).toBe('failed'); // offline
		expect(sendOutcome({ status: 500 })).toBe('failed');
	});
});

describe('the recovery link', () => {
	test('every form the link can take', () => {
		expect(readRecoveryLink(url('/reset-password?code=abc'))).toEqual({
			kind: 'code',
			code: 'abc'
		});
		expect(readRecoveryLink(url('/reset-password?token_hash=th&type=recovery'))).toEqual({
			kind: 'token_hash',
			type: 'recovery',
			tokenHash: 'th'
		});
		expect(
			readRecoveryLink(url('/reset-password#access_token=at&refresh_token=rt&type=recovery'))
		).toEqual({ kind: 'implicit' });
		expect(
			readRecoveryLink(
				url('/reset-password#error=access_denied&error_code=otp_expired&error_description=x')
			)
		).toEqual({ kind: 'error' });
		expect(readRecoveryLink(url('/reset-password?error_code=otp_expired&code=abc'))).toEqual({
			kind: 'error'
		});
		expect(readRecoveryLink(url('/reset-password'))).toEqual({ kind: 'none' });
	});

	test('PKCE code: exchanged once; a failed exchange is an expired link', async () => {
		const ok = fakeAuth({
			exchangeCodeForSession: vi.fn(async () => ({ data: { session: session() }, error: null }))
		});
		expect(await establishRecovery(ok.auth, { kind: 'code', code: 'abc' }, null)).toBe('u1');
		expect(ok.mocks.exchangeCodeForSession).toHaveBeenCalledWith('abc');
		expect(ok.unsubscribe).toHaveBeenCalled();
		const bad = fakeAuth();
		expect(await establishRecovery(bad.auth, { kind: 'code', code: 'abc' }, null)).toBeNull();
	});

	test('PKCE code already exchanged by the client as it started: its PASSWORD_RECOVERY counts', async () => {
		const f = fakeAuth();
		const done = establishRecovery(f.auth, { kind: 'code', code: 'abc' }, null);
		await Promise.resolve();
		await Promise.resolve();
		f.emit('PASSWORD_RECOVERY', session('u9'));
		expect(await done).toBe('u9');
	});

	test('token hash: verified as a recovery; a used or expired hash fails', async () => {
		const ok = fakeAuth({
			verifyOtp: vi.fn(async () => ({ data: { session: session() }, error: null }))
		});
		expect(
			await establishRecovery(
				ok.auth,
				{ kind: 'token_hash', tokenHash: 'th', type: 'recovery' },
				null
			)
		).toBe('u1');
		expect(ok.mocks.verifyOtp).toHaveBeenCalledWith({ token_hash: 'th', type: 'recovery' });
		const bad = fakeAuth();
		expect(
			await establishRecovery(
				bad.auth,
				{ kind: 'token_hash', tokenHash: 'th', type: 'recovery' },
				null
			)
		).toBeNull();
	});

	test('implicit tokens: the session supabase-js made from them', async () => {
		const ok = fakeAuth({ getSession: vi.fn(async () => ({ data: { session: session() } })) });
		expect(await establishRecovery(ok.auth, { kind: 'implicit' }, null)).toBe('u1');
		const bad = fakeAuth();
		expect(await establishRecovery(bad.auth, { kind: 'implicit' }, null)).toBeNull();
	});

	test('an error in the link is expired, whatever else it carries', async () => {
		const f = fakeAuth({ getSession: vi.fn(async () => ({ data: { session: session() } })) });
		expect(await establishRecovery(f.auth, { kind: 'error' }, 'u1')).toBeNull();
	});

	test('no link: a reload keeps this tab’s recovery; a plain session or nothing does not', async () => {
		const signedIn = { getSession: vi.fn(async () => ({ data: { session: session() } })) };
		expect(await establishRecovery(fakeAuth(signedIn).auth, { kind: 'none' }, 'u1', 10)).toBe('u1');
		expect(await establishRecovery(fakeAuth(signedIn).auth, { kind: 'none' }, null, 10)).toBeNull();
		expect(await establishRecovery(fakeAuth().auth, { kind: 'none' }, 'u1', 10)).toBeNull();
		// a PASSWORD_RECOVERY that arrives while waiting
		const f = fakeAuth();
		const done = establishRecovery(f.auth, { kind: 'none' }, null, 500);
		await Promise.resolve();
		await Promise.resolve();
		f.emit('SIGNED_IN', session('nope'));
		f.emit('PASSWORD_RECOVERY', session('u2'));
		expect(await done).toBe('u2');
	});

	test('the profile gate leaves both reset pages alone', () => {
		expect(profileGateTarget('missing', '/reset-password')).toBeNull();
		expect(profileGateTarget('missing', '/forgot-password')).toBeNull();
	});
});

describe('the new password', () => {
	test('length and match', () => {
		expect(passwordProblem('', '')).toBe('Enter a new password.');
		expect(passwordProblem('short', 'short')).toBe('Use at least 8 characters.');
		expect(passwordProblem('longenough', 'longenougH')).toBe('The passwords don’t match.');
		expect(passwordProblem('longenough', 'longenough')).toBeNull();
	});

	test('server answers become plain messages or the expired state', () => {
		expect(updateFailure({ status: 401 })).toEqual({ expired: true });
		expect(updateFailure({ status: 403, code: 'session_not_found' })).toEqual({ expired: true });
		expect(updateFailure({ status: 422, code: 'same_password' })).toEqual({
			message: 'Choose a password that’s different from your current one.'
		});
		expect(updateFailure({ status: 422, code: 'weak_password', reasons: ['pwned'] })).toEqual({
			message: 'That password has appeared in a data breach. Choose a different one.'
		});
		expect(
			'message' in updateFailure({ status: 422, code: 'weak_password', reasons: ['length'] })
		).toBe(true);
		expect(updateFailure({ status: 500 })).toEqual({
			message: 'We couldn’t update your password. Try again.'
		});
	});
});

describe('invite links (AMI-54, invite-only sign-up)', () => {
	test('an invite is told apart from a reset', () => {
		expect(linkPurpose(url('/reset-password?token_hash=th&type=invite'))).toBe('invite');
		expect(linkPurpose(url('/reset-password#access_token=at&type=invite'))).toBe('invite');
		expect(linkPurpose(url('/reset-password#access_token=at&type=recovery'))).toBe('recovery');
		expect(linkPurpose(url('/reset-password'))).toBe('recovery');
		expect(readRecoveryLink(url('/reset-password?token_hash=th&type=invite'))).toEqual({
			kind: 'token_hash',
			tokenHash: 'th',
			type: 'invite'
		});
	});

	test('an invite token hash is verified as an invite', async () => {
		const ok = fakeAuth({
			verifyOtp: vi.fn(async () => ({ data: { session: session('new') }, error: null }))
		});
		expect(
			await establishRecovery(
				ok.auth,
				{ kind: 'token_hash', tokenHash: 'th', type: 'invite' },
				null
			)
		).toBe('new');
		expect(ok.mocks.verifyOtp).toHaveBeenCalledWith({ token_hash: 'th', type: 'invite' });
	});

	test('links that land on the Site URL are passed on; anything else is not', () => {
		expect(forwardedAuthLink(url('/#access_token=at&refresh_token=rt&type=invite'))).toBe(
			'#access_token=at&refresh_token=rt&type=invite'
		);
		expect(forwardedAuthLink(url('/#access_token=at&type=recovery'))).toBe(
			'#access_token=at&type=recovery'
		);
		expect(forwardedAuthLink(url('/?token_hash=th&type=invite'))).toBe(
			'?token_hash=th&type=invite'
		);
		expect(forwardedAuthLink(url('/#error=access_denied&error_code=otp_expired'))).toBe(
			'#error=access_denied&error_code=otp_expired'
		);
		expect(forwardedAuthLink(url('/'))).toBeNull();
		expect(forwardedAuthLink(url('/#access_token=at&type=signup'))).toBeNull();
	});
});
