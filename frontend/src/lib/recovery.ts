// Forgot password (AMI-47): asking for a reset email, and turning the email's link into a
// recovery session on /reset-password. Nothing here logs the URL, the code or the tokens.
import type { AuthChangeEvent, Session } from '@supabase/supabase-js';
import { PASSWORD_MIN } from './account';

/** Resend unlocks this long after each send. */
export const RESEND_COOLDOWN_S = 60;

export const SENT_MESSAGE =
	'If an account exists for that email, we’ve sent a link to reset your password. Check your inbox and spam folder.';
export const RATE_LIMITED_MESSAGE = 'Too many emails were sent in the last hour. Try again later.';
export const SEND_FAILED_MESSAGE =
	'We couldn’t send the email. Check the address and try again in a moment.';
export const EXPIRED_MESSAGE = 'This link has expired or was already used.';
export const MISMATCH_MESSAGE = 'The passwords don’t match.';

type AuthErr = { status?: number; code?: string } | null | undefined;

/**
 * What a reset request's answer means for the page. Supabase answers 200 whether or not the
 * account exists, so "sent" never reveals one; its email rate limit (429,
 * `over_email_send_rate_limit`) gets its own plain message, and anything else a generic one.
 */
export function sendOutcome(error: AuthErr): 'sent' | 'rate_limited' | 'failed' {
	if (!error) return 'sent';
	if (
		error.status === 429 ||
		error.code === 'over_email_send_rate_limit' ||
		error.code === 'over_request_rate_limit'
	)
		return 'rate_limited';
	return 'failed';
}

/** The forms a recovery link can take, depending on the project's email template and flow. */
export type RecoveryLink =
	| { kind: 'error' }
	| { kind: 'code'; code: string }
	| { kind: 'token_hash'; tokenHash: string; type: LinkPurpose }
	| { kind: 'implicit' }
	| { kind: 'none' };

/**
 * Reads the link once, as the page opens: an error from Supabase (expired, used), a PKCE
 * `?code=`, a `token_hash` (custom email template), or the implicit `#access_token=…` that
 * supabase-js picks up itself when the client starts (this project's client: implicit flow).
 */
type LinkUrl = {
	search?: string;
	hash: string;
	searchParams: { get(name: string): string | null; has(name: string): boolean };
};

/** Which email the link came from: an invitation (AMI-54, invite-only sign-up) or a reset. */
export type LinkPurpose = 'invite' | 'recovery';

export function linkPurpose(url: LinkUrl): LinkPurpose {
	const hash = new URLSearchParams(url.hash.replace(/^#/, ''));
	return (url.searchParams.get('type') ?? hash.get('type')) === 'invite' ? 'invite' : 'recovery';
}

/**
 * An invite or recovery link that landed on the Site URL instead of /reset-password (the
 * default invite email does): its parameters, to pass on to /reset-password, or null.
 */
export function forwardedAuthLink(url: LinkUrl): string | null {
	const hash = new URLSearchParams(url.hash.replace(/^#/, ''));
	const q = url.searchParams;
	const type = q.get('type') ?? hash.get('type');
	const isLink =
		type === 'invite' ||
		type === 'recovery' ||
		q.has('error_code') ||
		hash.has('error_code') ||
		q.has('token_hash');
	return isLink ? (url.search ?? '') + url.hash : null;
}

export function readRecoveryLink(url: LinkUrl): RecoveryLink {
	const hash = new URLSearchParams(url.hash.replace(/^#/, ''));
	const q = url.searchParams;
	const has = (k: string) => q.has(k) || hash.has(k);
	if (has('error') || has('error_code') || has('error_description')) return { kind: 'error' };
	const code = q.get('code');
	if (code) return { kind: 'code', code };
	const tokenHash = q.get('token_hash') ?? hash.get('token_hash');
	if (tokenHash) return { kind: 'token_hash', tokenHash, type: linkPurpose(url) };
	if (hash.has('access_token')) return { kind: 'implicit' };
	return { kind: 'none' };
}

/** The slice of `supabase.auth` the recovery uses (mocked in tests). */
export interface RecoveryAuth {
	getSession(): Promise<{ data: { session: Session | null } }>;
	exchangeCodeForSession(
		code: string
	): Promise<{ data: { session: Session | null }; error: unknown }>;
	verifyOtp(params: {
		token_hash: string;
		type: LinkPurpose;
	}): Promise<{ data: { session: Session | null }; error: unknown }>;
	onAuthStateChange(cb: (event: AuthChangeEvent, session: Session | null) => void): {
		data: { subscription: { unsubscribe(): void } };
	};
}

/** Remembers, for this tab, which user a link was handled for, so a reload keeps the form. */
export const RECOVERY_KEY = 'ami.recovery';

/**
 * Sets up the recovery session from the link. Resolves the user's id, or null when the link
 * is expired, used or invalid. With no link in the URL (a reload after the address bar was
 * cleaned), it accepts the tab's remembered recovery or a `PASSWORD_RECOVERY` event that
 * arrives within `waitMs`.
 */
export async function establishRecovery(
	auth: RecoveryAuth,
	link: RecoveryLink,
	remembered: string | null,
	waitMs = 1500
): Promise<string | null> {
	let recovered: ((s: Session | null) => void) | null = null;
	const event = new Promise<Session | null>((done) => (recovered = done));
	const sub = auth.onAuthStateChange((e, s) => {
		if (e === 'PASSWORD_RECOVERY') recovered?.(s);
	});
	const within = (ms: number) =>
		Promise.race([event, new Promise<null>((done) => setTimeout(() => done(null), ms))]);
	try {
		switch (link.kind) {
			case 'error':
				return null;
			case 'code': {
				const res = await auth.exchangeCodeForSession(link.code);
				if (!res.error && res.data.session) return res.data.session.user.id;
				// a PKCE client exchanges the code itself as it starts, and says so
				return (await within(300))?.user.id ?? null;
			}
			case 'token_hash': {
				const res = await auth.verifyOtp({ token_hash: link.tokenHash, type: link.type });
				return !res.error && res.data.session ? res.data.session.user.id : null;
			}
			case 'implicit': {
				// supabase-js read the tokens while starting; getSession waits for that
				const { data } = await auth.getSession();
				return data.session?.user.id ?? null;
			}
			case 'none': {
				const { data } = await auth.getSession();
				if (data.session && remembered && data.session.user.id === remembered)
					return data.session.user.id;
				return (await within(waitMs))?.user.id ?? null;
			}
		}
	} finally {
		sub.data.subscription.unsubscribe();
	}
}

/** The new password's problem, or null. */
export function passwordProblem(password: string, confirm: string): string | null {
	if (!password) return 'Enter a new password.';
	if (password.length < PASSWORD_MIN) return `Use at least ${PASSWORD_MIN} characters.`;
	if (password !== confirm) return MISMATCH_MESSAGE;
	return null;
}

type UpdateErr = { status?: number; code?: string; reasons?: string[] } | null | undefined;

/**
 * What a failed `updateUser({ password })` means: the link's session is gone ('expired'), or a
 * plain message for the form. Raw server text is never shown.
 */
export function updateFailure(error: UpdateErr): { expired: true } | { message: string } {
	const code = error?.code ?? '';
	if (
		error?.status === 401 ||
		error?.status === 403 ||
		['session_not_found', 'session_expired', 'bad_jwt', 'refresh_token_not_found'].includes(code)
	)
		return { expired: true };
	if (code === 'same_password')
		return { message: 'Choose a password that’s different from your current one.' };
	if (code === 'weak_password') {
		return error?.reasons?.includes('pwned')
			? { message: 'That password has appeared in a data breach. Choose a different one.' }
			: {
					message: 'That password is too weak. Make it longer, with letters, numbers and symbols.'
				};
	}
	if (error?.status === 429) return { message: 'Too many attempts. Wait a minute and try again.' };
	return { message: 'We couldn’t update your password. Try again.' };
}
