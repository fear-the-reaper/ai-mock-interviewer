import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

// A mocked Supabase client; the link's code and tokens are short fakes.
const h = vi.hoisted(() => {
	const unsubscribe = () => {};
	return {
		url: new URL('http://localhost/reset-password'),
		listeners: [] as ((e: string, s: unknown) => void)[],
		auth: {
			getSession: vi.fn(),
			exchangeCodeForSession: vi.fn(),
			verifyOtp: vi.fn(),
			updateUser: vi.fn(),
			onAuthStateChange: vi.fn()
		},
		unsubscribe,
		ensureProfile: vi.fn(),
		goto: vi.fn()
	};
});
vi.mock('../../lib/supabase', () => ({ supabase: () => ({ auth: h.auth }) }));
vi.mock('../../lib/account', async (orig) => ({
	...(await orig<typeof import('../../lib/account')>()),
	ensureProfile: h.ensureProfile
}));
vi.mock('$app/navigation', () => ({ goto: h.goto }));
vi.mock('$app/state', () => ({
	page: {
		get url() {
			return h.url;
		}
	}
}));
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));

import Page from './+page.svelte';

const SESSION = { user: { id: 'u1', email: 'sam@example.com' } };
const CLEAN = { shallow: true, replace: true, state: {} };
const at = (path: string) => (h.url = new URL(`http://localhost${path}`));
const fill = (id: string, value: string) =>
	fireEvent.input(screen.getByTestId(id), { target: { value } });
const ready = () => screen.findByTestId('new-password', {}, { timeout: 3000 });

describe('/reset-password', () => {
	beforeEach(() => {
		at('/reset-password');
		h.listeners = [];
		h.auth.getSession.mockReset().mockResolvedValue({ data: { session: null } });
		h.auth.exchangeCodeForSession
			.mockReset()
			.mockResolvedValue({ data: { session: null }, error: { status: 400 } });
		h.auth.verifyOtp
			.mockReset()
			.mockResolvedValue({ data: { session: null }, error: { status: 403 } });
		h.auth.updateUser.mockReset().mockResolvedValue({ data: { user: SESSION.user }, error: null });
		h.auth.onAuthStateChange.mockReset().mockImplementation((cb) => {
			h.listeners.push(cb);
			return { data: { subscription: { unsubscribe: h.unsubscribe } } };
		});
		h.ensureProfile.mockReset().mockResolvedValue('ok');
		h.goto.mockReset();
		sessionStorage.clear();
	});
	afterEach(() => vi.restoreAllMocks());

	test('implicit link: the form shows, the tokens leave the address bar and nothing is logged', async () => {
		const logged = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) =>
			vi.spyOn(console, m).mockImplementation(() => {})
		);
		at(
			'/reset-password#access_token=at-fake1&refresh_token=rt-fake1&expires_in=3600&type=recovery'
		);
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		expect(screen.getByTestId('reset-checking')).toBeTruthy();
		await ready();
		expect(h.goto).toHaveBeenCalledWith('/reset-password', CLEAN);
		expect(sessionStorage.getItem('ami.recovery')).toBe('u1');
		for (const spy of logged)
			for (const call of spy.mock.calls)
				expect(JSON.stringify(call)).not.toMatch(/at-fake1|rt-fake1|access_token/);
	});

	test('PKCE link: the code is exchanged', async () => {
		at('/reset-password?code=c-fake1');
		h.auth.exchangeCodeForSession.mockResolvedValue({ data: { session: SESSION }, error: null });
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		await ready();
		expect(h.auth.exchangeCodeForSession).toHaveBeenCalledWith('c-fake1');
		expect(h.goto).toHaveBeenCalledWith('/reset-password', CLEAN);
	});

	test('token-hash link: verified as a recovery', async () => {
		at('/reset-password?token_hash=th-fake1&type=recovery');
		h.auth.verifyOtp.mockResolvedValue({ data: { session: SESSION }, error: null });
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		await ready();
		expect(h.auth.verifyOtp).toHaveBeenCalledWith({ token_hash: 'th-fake1', type: 'recovery' });
	});

	test('a PASSWORD_RECOVERY event shows the form', async () => {
		render(Page);
		await waitFor(() => expect(h.listeners.length).toBeGreaterThan(0));
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		h.listeners.forEach((cb) => cb('PASSWORD_RECOVERY', SESSION));
		await ready();
	});

	test('an expired or used link says so and offers a new one, without Supabase’s text', async () => {
		at(
			'/reset-password#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid+or+has+expired'
		);
		render(Page);
		const box = await screen.findByTestId('reset-expired');
		expect(box.textContent).toContain('This link has expired or was already used.');
		expect(box.textContent).not.toContain('Email link is invalid');
		expect(screen.getByTestId('send-new-link').getAttribute('href')).toBe('/forgot-password');
		expect(h.goto).toHaveBeenCalledWith('/reset-password', CLEAN);
		expect(h.goto).toHaveBeenCalledTimes(1); // the clean-up only: no guard bounces the page
	});

	test('a used PKCE code is expired too', async () => {
		at('/reset-password?code=c-used');
		render(Page);
		await screen.findByTestId('reset-expired', {}, { timeout: 3000 });
		expect(h.auth.updateUser).not.toHaveBeenCalled();
	});

	test('opening the page with no link and no recovery: expired, not sent to sign in', async () => {
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } }); // signed in normally
		render(Page);
		await screen.findByTestId('reset-expired', {}, { timeout: 3000 });
		expect(h.goto).not.toHaveBeenCalled(); // not sent to sign in, nothing to clean
	});

	test('a reload in the same tab keeps the form', async () => {
		sessionStorage.setItem('ami.recovery', 'u1');
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		expect(await ready()).toBeTruthy();
		expect(h.goto).not.toHaveBeenCalled(); // nothing left to clean
	});

	test('length, match and show/hide', async () => {
		sessionStorage.setItem('ami.recovery', 'u1');
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		await ready();
		await fill('new-password', 'short');
		await fill('confirm-password', 'short');
		await fireEvent.click(screen.getByTestId('update-password'));
		expect(screen.getByTestId('reset-problem').textContent).toBe('Use at least 8 characters.');
		expect(screen.getByTestId('new-password').getAttribute('aria-invalid')).toBe('true');
		await fill('new-password', 'longenough1');
		await fill('confirm-password', 'longenough2');
		await fireEvent.click(screen.getByTestId('update-password'));
		expect(screen.getByTestId('reset-problem').textContent).toBe('The passwords don’t match.');
		expect(screen.getByTestId('confirm-password').getAttribute('aria-invalid')).toBe('true');
		expect(h.auth.updateUser).not.toHaveBeenCalled();
		expect(screen.getByTestId('new-password').getAttribute('type')).toBe('password');
		await fireEvent.click(screen.getByTestId('toggle-password'));
		expect(screen.getByTestId('new-password').getAttribute('type')).toBe('text');
		expect(screen.getByTestId('confirm-password').getAttribute('type')).toBe('text');
		expect(screen.getByTestId('toggle-password').getAttribute('aria-pressed')).toBe('true');
	});

	test('success: "Password updated", then on to /interviews signed in', async () => {
		sessionStorage.setItem('ami.recovery', 'u1');
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		await ready();
		await fill('new-password', 'a-new-pass1');
		await fill('confirm-password', 'a-new-pass1');
		await fireEvent.click(screen.getByTestId('update-password'));
		await screen.findByText('Password updated');
		expect(h.auth.updateUser).toHaveBeenCalledWith({ password: 'a-new-pass1' });
		expect(sessionStorage.getItem('ami.recovery')).toBeNull();
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/interviews'), { timeout: 3000 });
	});

	test('success without a profile goes through Complete your profile first', async () => {
		sessionStorage.setItem('ami.recovery', 'u1');
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		h.ensureProfile.mockResolvedValue('missing');
		render(Page);
		await ready();
		await fill('new-password', 'a-new-pass1');
		await fill('confirm-password', 'a-new-pass1');
		await fireEvent.click(screen.getByTestId('update-password'));
		await waitFor(
			() => expect(h.goto).toHaveBeenCalledWith('/profile/complete?next=%2Finterviews'),
			{ timeout: 3000 }
		);
	});

	test('server answers: a weak password is explained; a lost session is the expired state', async () => {
		sessionStorage.setItem('ami.recovery', 'u1');
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		h.auth.updateUser.mockResolvedValueOnce({
			data: null,
			error: { status: 422, code: 'weak_password', reasons: ['pwned'], message: 'raw text' }
		});
		render(Page);
		await ready();
		await fill('new-password', 'password1');
		await fill('confirm-password', 'password1');
		await fireEvent.click(screen.getByTestId('update-password'));
		await waitFor(() =>
			expect(screen.getByTestId('reset-problem').textContent).toBe(
				'That password has appeared in a data breach. Choose a different one.'
			)
		);
		expect(document.body.textContent).not.toContain('raw text');
		h.auth.updateUser.mockResolvedValueOnce({
			data: null,
			error: { status: 403, code: 'session_not_found', message: 'raw text' }
		});
		await fireEvent.click(screen.getByTestId('update-password'));
		await screen.findByTestId('reset-expired');
		expect(sessionStorage.getItem('ami.recovery')).toBeNull();
	});

	test('AMI-54: an invitation link sets the first password, then Complete your profile', async () => {
		at('/reset-password?token_hash=th-inv1&type=invite');
		h.auth.verifyOtp.mockResolvedValue({ data: { session: SESSION }, error: null });
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		h.ensureProfile.mockResolvedValue('missing'); // invited users have no profile yet
		render(Page);
		await ready();
		expect(h.auth.verifyOtp).toHaveBeenCalledWith({ token_hash: 'th-inv1', type: 'invite' });
		expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Set your password');
		await fill('new-password', 'a-new-pass1');
		await fill('confirm-password', 'a-new-pass1');
		await fireEvent.click(screen.getByTestId('update-password'));
		await screen.findByText('Password set');
		await waitFor(
			() => expect(h.goto).toHaveBeenCalledWith('/profile/complete?next=%2Finterviews'),
			{ timeout: 3000 }
		);
	});

	test('AMI-54: the default invite email’s implicit link works the same way', async () => {
		at('/reset-password#access_token=at-inv1&refresh_token=rt-inv1&expires_in=3600&type=invite');
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		await ready();
		expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Set your password');
		expect(h.goto).toHaveBeenCalledWith('/reset-password', CLEAN);
	});

	test('AMI-61: setting a password shows the agreement line', async () => {
		at('/reset-password?token_hash=th-inv2&type=invite');
		h.auth.verifyOtp.mockResolvedValue({ data: { session: SESSION }, error: null });
		h.auth.getSession.mockResolvedValue({ data: { session: SESSION } });
		render(Page);
		await ready();
		const agree = screen.getByTestId('agreement');
		expect(agree.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'By continuing you agree to the Terms and Privacy notice.'
		);
		expect(agree.querySelector('a[href="/terms"]')).not.toBeNull();
		expect(agree.querySelector('a[href="/privacy"]')).not.toBeNull();
	});
});
