import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
	signUp: vi.fn(),
	signInWithPassword: vi.fn(),
	ensureProfile: vi.fn(async () => 'ok'),
	goto: vi.fn(),
	url: new URL('http://localhost/login')
}));
vi.mock('../../lib/supabase', () => ({
	supabase: () => ({ auth: { signUp: h.signUp, signInWithPassword: h.signInWithPassword } })
}));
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

const fill = (id: string, value: string) =>
	fireEvent.input(screen.getByTestId(id), { target: { value } });

async function fillSignup() {
	await fill('first-name', 'Hussain');
	await fill('last-name', 'Khan');
	await fill('date-of-birth', '1995-03-14');
	await fireEvent.change(screen.getByTestId('country'), { target: { value: 'PK' } });
	await fill('email', 'h@k.co');
	await fill('password', 'longenough');
}

describe('/login', () => {
	beforeEach(() => {
		h.signUp.mockReset();
		h.signInWithPassword.mockReset();
		h.ensureProfile.mockReset().mockResolvedValue('ok');
		h.goto.mockReset();
		h.url = new URL('http://localhost/login');
	});

	test('create account shows inline errors per field and sends nothing', async () => {
		render(Page);
		await fireEvent.click(screen.getByTestId('tab-sign-up'));
		await fireEvent.click(screen.getByTestId('sign-up'));
		expect(screen.getByText('Enter your first name.')).toBeTruthy();
		expect(screen.getByText('Enter your last name.')).toBeTruthy();
		expect(screen.getByText('Enter your date of birth.')).toBeTruthy();
		expect(screen.getByText('Choose your country.')).toBeTruthy();
		expect(screen.getByText('Enter a valid email address.')).toBeTruthy();
		expect(screen.getByTestId('first-name').getAttribute('aria-invalid')).toBe('true');
		expect(h.signUp).not.toHaveBeenCalled();
	});

	test('sign-up stores the profile in metadata and goes to check-email; the button spins meanwhile', async () => {
		let release!: (v: unknown) => void;
		h.signUp.mockReturnValue(new Promise((r) => (release = r)));
		h.url = new URL('http://localhost/login?mode=signup');
		render(Page);
		await fillSignup();
		await fireEvent.click(screen.getByTestId('sign-up'));
		const btn = screen.getByTestId('sign-up') as HTMLButtonElement;
		await waitFor(() => expect(btn.disabled).toBe(true));
		expect(btn.textContent).toContain('Creating account…');
		expect(btn.querySelector('[role="status"]')).not.toBeNull();
		release({ data: { session: null, user: { id: 'u1' } }, error: null });
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/signup/check-email?email=h%40k.co'));
		const arg = h.signUp.mock.calls[0][0];
		expect(arg.email).toBe('h@k.co');
		expect(arg.options.data).toEqual({
			first_name: 'Hussain',
			last_name: 'Khan',
			full_name: 'Hussain Khan',
			date_of_birth: '1995-03-14',
			country: 'PK'
		});
		expect(arg.options.emailRedirectTo).toBe(`${location.origin}/auth/confirmed`);
	});

	test('an existing email is reported next to the email field', async () => {
		h.signUp.mockResolvedValue({ data: {}, error: { message: 'User already registered' } });
		h.url = new URL('http://localhost/login?mode=signup');
		render(Page);
		await fillSignup();
		await fireEvent.click(screen.getByTestId('sign-up'));
		expect(await screen.findByText('An account with this email already exists.')).toBeTruthy();
	});

	test('sign-in: wrong password message; success checks the profile and follows ?next', async () => {
		h.signInWithPassword.mockResolvedValueOnce({ error: { message: 'Invalid login credentials' } });
		h.url = new URL('http://localhost/login?next=/interviews/new');
		render(Page);
		await fill('email', 'h@k.co');
		await fill('password', 'whatever1');
		await fireEvent.click(screen.getByTestId('sign-in'));
		expect((await screen.findByTestId('auth-error')).textContent).toContain(
			'Wrong email or password.'
		);
		h.signInWithPassword.mockResolvedValueOnce({ data: { session: {} }, error: null });
		await fireEvent.click(screen.getByTestId('sign-in'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/interviews/new'));
		expect(h.ensureProfile).toHaveBeenCalled();
	});

	test('sign-in for an account without a profile goes to Complete your profile', async () => {
		h.signInWithPassword.mockResolvedValue({ data: { session: {} }, error: null });
		h.ensureProfile.mockResolvedValue('missing');
		render(Page);
		await fill('email', 'h@k.co');
		await fill('password', 'whatever1');
		await fireEvent.click(screen.getByTestId('sign-in'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/profile/complete?next=%2F'));
	});

	test('unconfirmed email offers to resend the link', async () => {
		h.signInWithPassword.mockResolvedValue({ error: { message: 'Email not confirmed' } });
		render(Page);
		await fill('email', 'h@k.co');
		await fill('password', 'whatever1');
		await fireEvent.click(screen.getByTestId('sign-in'));
		const err = await screen.findByTestId('auth-error');
		expect(err.querySelector('a')?.getAttribute('href')).toBe('/signup/check-email?email=h%40k.co');
	});

	test('"Forgot password?" sits by the password on sign-in and carries the typed email', async () => {
		render(Page);
		const link = screen.getByTestId('forgot-password');
		expect(link.textContent).toBe('Forgot password?');
		expect(link.getAttribute('href')).toBe('/forgot-password');
		await fill('email', ' sam+1@example.com ');
		expect(screen.getByTestId('forgot-password').getAttribute('href')).toBe(
			'/forgot-password?email=sam%2B1%40example.com'
		);
		await fireEvent.click(screen.getByTestId('tab-sign-up'));
		expect(screen.queryByTestId('forgot-password')).toBeNull();
	});

	test('AMI-54: with sign-ups turned off, Create account says it is by invitation', async () => {
		h.signUp.mockResolvedValue({
			data: { session: null, user: null },
			error: {
				status: 422,
				code: 'signup_disabled',
				message: 'Signups not allowed for this instance'
			}
		});
		render(Page);
		await fireEvent.click(screen.getByTestId('tab-sign-up'));
		await fillSignup();
		await fireEvent.click(screen.getByTestId('sign-up'));
		const err = await screen.findByTestId('auth-error');
		expect(err.textContent?.trim()).toBe('Sign-up is by invitation for now.');
		expect(document.body.textContent).not.toContain('Signups not allowed');
		expect(h.goto).not.toHaveBeenCalled();
	});

	test('AMI-61: sign-in links the Privacy notice and Terms; Create account says you agree', async () => {
		render(Page);
		const links = screen.getByTestId('legal-links');
		expect(links.querySelector('a[href="/privacy"]')?.textContent).toBe('Privacy notice');
		expect(links.querySelector('a[href="/terms"]')?.textContent).toBe('Terms');
		await fireEvent.click(screen.getByTestId('tab-sign-up'));
		const agree = screen.getByTestId('agreement');
		expect(agree.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'By creating an account you agree to the Terms and Privacy notice.'
		);
	});
});
