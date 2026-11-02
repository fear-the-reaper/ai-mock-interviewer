import { describe, test, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/svelte';

vi.mock('$app/paths', () => ({ resolve: (p: string) => p }));

import Page from './+page.svelte';

describe('/terms (AMI-61)', () => {
	test('renders without a session; the governing law stays visibly open', () => {
		render(Page);
		expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Terms of use');
		expect(screen.getByTestId('effective').textContent).toBe('Effective 2026-11-03');
		const text = screen.getByTestId('legal-page').textContent ?? '';
		for (const fact of [
			'not admissions, career, legal or medical advice',
			'Match outcome',
			'fictional characters',
			'in beta',
			'limited number of interviews at a time',
			'one person',
			'Don’t scrape AMI',
			'stays yours',
			'suspend or close an account',
			'As far as the law allows',
			'hello@shahmat.dev'
		])
			expect(text, fact).toContain(fact);
		expect(screen.getByTestId('governing-law').textContent).toBe('[to be confirmed by the owner]');
		expect(screen.getAllByRole('link', { name: 'Privacy notice' })[0].getAttribute('href')).toBe(
			'/privacy'
		);
	});
});
