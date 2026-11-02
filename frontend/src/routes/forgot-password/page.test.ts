import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

// A mocked Supabase client: no email is ever sent from tests (each one counts against the
// project's hourly limit).
const h = vi.hoisted(() => ({
	reset: vi.fn(),
	url: new URL('http://localhost/forgot-password')
}));
vi.mock('../../lib/supabase', () => ({
	supabase: () => ({ auth: { resetPasswordForEmail: h.reset } })
}));
vi.mock('$app/state', () => ({
	page: {
		get url() {
			return h.url;
		}
	}
}));
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));

import Page from './+page.svelte';

const SENT =
	'If an account exists for that email, we’ve sent a link to reset your password. Check your inbox and spam folder.';
const button = () => screen.getByTestId('send-reset') as HTMLButtonElement;

describe('/forgot-password', () => {
	beforeEach(() => {
		h.reset.mockReset().mockResolvedValue({ data: {}, error: null });
		h.url = new URL('http://localhost/forgot-password');
	});
	afterEach(() => vi.useRealTimers());

	test('the email typed on sign-in comes along; a bad address sends nothing', async () => {
		h.url = new URL('http://localhost/forgot-password?email=sam%40example.com');
		render(Page);
		expect((screen.getByTestId('email') as HTMLInputElement).value).toBe('sam@example.com');
		await fireEvent.input(screen.getByTestId('email'), { target: { value: '' } });
		await fireEvent.click(button());
		expect(screen.getByText('Enter your email address.')).toBeTruthy();
		await fireEvent.input(screen.getByTestId('email'), { target: { value: 'not-an-email' } });
		await fireEvent.click(button());
		expect(screen.getByText('Enter a valid email address.')).toBeTruthy();
		expect(h.reset).not.toHaveBeenCalled();
		expect(screen.getByTestId('back-to-sign-in').getAttribute('href')).toBe('/login');
	});

	test('sends the reset link to /reset-password and always shows the same confirmation', async () => {
		render(Page);
		await fireEvent.input(screen.getByTestId('email'), { target: { value: ' sam@example.com ' } });
		await fireEvent.click(button());
		await waitFor(() => expect(screen.getByTestId('reset-sent').textContent).toBe(SENT));
		expect(h.reset).toHaveBeenCalledWith('sam@example.com', {
			redirectTo: `${location.origin}/reset-password`
		});
		expect(screen.queryByTestId('reset-error')).toBeNull();
	});

	test('Resend unlocks after 60 seconds', async () => {
		vi.useFakeTimers({ shouldAdvanceTime: true });
		render(Page);
		await fireEvent.input(screen.getByTestId('email'), { target: { value: 'sam@example.com' } });
		await fireEvent.click(button());
		await waitFor(() => expect(button().textContent).toContain('Resend (60s)'));
		expect(button().disabled).toBe(true);
		await fireEvent.click(button());
		expect(h.reset).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(59_000);
		expect(button().disabled).toBe(true);
		await vi.advanceTimersByTimeAsync(1_000);
		await waitFor(() => expect(button().disabled).toBe(false));
		expect(button().textContent?.trim()).toBe('Resend');
		await fireEvent.click(button());
		await waitFor(() => expect(h.reset).toHaveBeenCalledTimes(2));
	});

	test('the email rate limit gets a plain message, never the raw error', async () => {
		h.reset.mockResolvedValue({
			data: null,
			error: {
				status: 429,
				code: 'over_email_send_rate_limit',
				message: 'email rate limit exceeded'
			}
		});
		render(Page);
		await fireEvent.input(screen.getByTestId('email'), { target: { value: 'sam@example.com' } });
		await fireEvent.click(button());
		await waitFor(() =>
			expect(screen.getByTestId('reset-error').textContent).toBe(
				'Too many emails were sent in the last hour. Try again later.'
			)
		);
		expect(document.body.textContent).not.toContain('rate limit exceeded');
		expect(screen.queryByTestId('reset-sent')).toBeNull();
		expect(button().disabled).toBe(true); // the cooldown applies here too
	});

	test('other failures say so generically and allow a retry', async () => {
		h.reset.mockResolvedValueOnce({
			data: null,
			error: { status: 500, message: 'Error sending recovery email: smtp 535' }
		});
		render(Page);
		await fireEvent.input(screen.getByTestId('email'), { target: { value: 'sam@example.com' } });
		await fireEvent.click(button());
		await waitFor(() =>
			expect(screen.getByTestId('reset-error').textContent).toBe(
				'We couldn’t send the email. Check the address and try again in a moment.'
			)
		);
		expect(document.body.textContent).not.toContain('smtp');
		expect(button().disabled).toBe(false);
		h.reset.mockRejectedValueOnce(new Error('Failed to fetch'));
		await fireEvent.click(button());
		await waitFor(() => expect(h.reset).toHaveBeenCalledTimes(2));
		expect(document.body.textContent).not.toContain('Failed to fetch');
	});

	test('AMI-61: links the Privacy notice and Terms', () => {
		render(Page);
		const links = screen.getByTestId('legal-links');
		expect(links.querySelector('a[href="/privacy"]')).not.toBeNull();
		expect(links.querySelector('a[href="/terms"]')).not.toBeNull();
	});
});
