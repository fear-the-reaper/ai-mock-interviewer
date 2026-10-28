import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({ resend: vi.fn() }));
vi.mock('../../../lib/supabase', () => ({ supabase: () => ({ auth: { resend: h.resend } }) }));
vi.mock('$app/state', () => ({
	page: { url: new URL('http://localhost/signup/check-email?email=h%40k.co') }
}));
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));

import Page from './+page.svelte';

describe('/signup/check-email', () => {
	beforeEach(() => h.resend.mockReset());

	test('names the address, resends once, then cools down', async () => {
		h.resend.mockResolvedValue({ error: null });
		render(Page);
		expect(screen.getByTestId('sent-to').textContent).toBe('h@k.co');
		expect(screen.getByTestId('back-to-sign-in').getAttribute('href')).toBe('/login');
		const btn = screen.getByTestId('resend') as HTMLButtonElement;
		await fireEvent.click(btn);
		await screen.findByTestId('resend-notice');
		expect(h.resend).toHaveBeenCalledWith({
			type: 'signup',
			email: 'h@k.co',
			options: { emailRedirectTo: `${location.origin}/auth/confirmed` }
		});
		await waitFor(() => expect(btn.disabled).toBe(true));
		expect(btn.textContent).toMatch(/Resend email \(\d+s\)/);
		await fireEvent.click(btn);
		expect(h.resend).toHaveBeenCalledTimes(1);
	});

	test("Supabase's rate limit is explained in plain words", async () => {
		h.resend.mockResolvedValue({
			error: { message: 'For security purposes, you can only request this after 42 seconds.' }
		});
		render(Page);
		await fireEvent.click(screen.getByTestId('resend'));
		expect((await screen.findByTestId('resend-error')).textContent).toMatch(/wait a little/);
	});
});
