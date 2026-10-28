import { describe, test, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';

const h = vi.hoisted(() => ({ saveProfile: vi.fn(async () => {}), goto: vi.fn() }));
vi.mock('../../../lib/supabase', () => ({
	supabase: () => ({
		auth: {
			getUser: async () => ({
				data: { user: { id: 'u1', user_metadata: { full_name: 'Hussain Khan' } } }
			})
		}
	})
}));
vi.mock('../../../lib/guard', () => ({ requireAuth: async () => true }));
vi.mock('../../../lib/account', async (orig) => ({
	...(await orig<typeof import('../../../lib/account')>()),
	saveProfile: h.saveProfile
}));
vi.mock('$app/navigation', () => ({ goto: h.goto }));
vi.mock('$app/state', () => ({
	page: { url: new URL('http://localhost/profile/complete?next=/interviews') }
}));
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));

import Page from './+page.svelte';

describe('/profile/complete', () => {
	test('prefills the name from an older account, validates, saves, then continues', async () => {
		render(Page);
		const first = (await screen.findByTestId('first-name')) as HTMLInputElement;
		expect(first.value).toBe('Hussain');
		expect((screen.getByTestId('last-name') as HTMLInputElement).value).toBe('Khan');
		await fireEvent.click(screen.getByTestId('save-profile'));
		expect(screen.getByText('Enter your date of birth.')).toBeTruthy();
		expect(h.saveProfile).not.toHaveBeenCalled();
		await fireEvent.input(screen.getByTestId('date-of-birth'), { target: { value: '1995-03-14' } });
		await fireEvent.change(screen.getByTestId('country'), { target: { value: 'PK' } });
		await fireEvent.click(screen.getByTestId('save-profile'));
		await waitFor(() => expect(h.goto).toHaveBeenCalledWith('/interviews'));
		expect(h.saveProfile).toHaveBeenCalledWith(expect.anything(), {
			first_name: 'Hussain',
			last_name: 'Khan',
			date_of_birth: '1995-03-14',
			country: 'PK'
		});
	});
});
