import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({
	getSession: vi.fn(),
	ensureProfile: vi.fn(),
	goto: vi.fn(),
	url: new URL('http://localhost/auth/confirmed')
}));
vi.mock('../../../lib/supabase', () => ({
	supabase: () => ({
		auth: {
			getSession: h.getSession,
			onAuthStateChange: () => ({ data: { subscription: { unsubscribe() {} } } })
		}
	})
}));
vi.mock('../../../lib/account', () => ({ ensureProfile: h.ensureProfile }));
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

describe('/auth/confirmed', () => {
	beforeEach(() => {
		h.getSession.mockReset();
		h.ensureProfile.mockReset();
		h.goto.mockReset();
		h.url = new URL('http://localhost/auth/confirmed');
	});

	test('signed in by the link: profile created from metadata, then home', async () => {
		h.getSession.mockResolvedValue({ data: { session: { user: { id: 'u1' } } } });
		h.ensureProfile.mockResolvedValue('created');
		render(Page);
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/'));
		expect(screen.getByTestId('auth-confirmed').textContent).toContain('Email confirmed');
	});

	test('a missing profile goes to Complete your profile', async () => {
		h.getSession.mockResolvedValue({ data: { session: { user: { id: 'u1' } } } });
		h.ensureProfile.mockResolvedValue('missing');
		render(Page);
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/profile/complete'));
	});

	test('an expired link shows the error from the URL', async () => {
		h.url = new URL(
			'http://localhost/auth/confirmed#error=access_denied&error_description=Email+link+is+invalid+or+has+expired'
		);
		render(Page);
		expect((await screen.findByTestId('confirm-error')).textContent).toBe(
			'Email link is invalid or has expired'
		);
		expect(h.goto).not.toHaveBeenCalled();
	});
});
