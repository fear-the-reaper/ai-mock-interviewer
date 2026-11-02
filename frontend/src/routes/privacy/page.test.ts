import { describe, test, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/svelte';

// Public: rendered with no session and no Supabase client at all.
vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));

import Page from './+page.svelte';

describe('/privacy (AMI-61)', () => {
	test('renders without a session: who, what, what not, who processes it, rights, age', () => {
		render(Page);
		expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Privacy notice');
		expect(screen.getByTestId('effective').textContent).toBe('Effective 2026-11-03');
		const text = (screen.getByTestId('legal-page').textContent ?? '').replace(/\s+/g, ' ');
		for (const fact of [
			'Shahmat Industries',
			'hello@shahmat.dev',
			'first and last name, date of birth, country and email address',
			'It includes what you said',
			'never what you said',
			'It is never saved',
			'never sent',
			'Analytics or advertising trackers.',
			'Vertex AI',
			'Supabase',
			'Cloudflare',
			'Google Fonts',
			'The database is hosted in Australia (Sydney).',
			'stored and processed in the United States (our server and Google’s AI models) and in Australia (our database)',
			'Cloudflare’s global network',
			'within 30 days',
			'data protection authority',
			'13 or older'
		])
			expect(text, fact).toContain(fact);
		const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent);
		expect(headings).toEqual([
			'Who we are',
			'What we collect',
			'What we don’t collect',
			'Why we use it',
			'Who processes it',
			'How long we keep it',
			'Your rights',
			'Age',
			'Changes to this notice'
		]);
		expect(screen.getAllByRole('link', { name: 'Terms of use' })[0].getAttribute('href')).toBe(
			'/terms'
		);
	});
});
