import { describe, test, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/svelte';
import TagInput from './TagInput.svelte';

describe('TagInput', () => {
	test('autocompletes from tags in use, adds with Enter, removes with Backspace', async () => {
		render(TagInput, { tags: [], known: ['behavioural', 'backend', 'general'] });
		const input = screen.getByTestId('tag-input');
		await fireEvent.focus(input);
		await fireEvent.input(input, { target: { value: 'b' } });
		expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual([
			'behavioural',
			'backend'
		]);
		await fireEvent.keyDown(input, { key: 'ArrowDown' });
		await fireEvent.keyDown(input, { key: 'ArrowDown' });
		await fireEvent.keyDown(input, { key: 'Enter' });
		expect(
			screen.getAllByTestId('tag-chip').map((c) => c.textContent?.replace('✕', '').trim())
		).toEqual(['backend']);
		await fireEvent.input(input, { target: { value: 'System  Design' } });
		await fireEvent.keyDown(input, { key: ',' });
		expect(screen.getAllByTestId('tag-chip')).toHaveLength(2);
		await fireEvent.input(input, { target: { value: '' } });
		await fireEvent.keyDown(input, { key: 'Backspace' });
		expect(screen.getAllByTestId('tag-chip')).toHaveLength(1);
	});

	test('characters the backend rejects are explained and not added', async () => {
		render(TagInput, { tags: [], known: [] });
		const input = screen.getByTestId('tag-input');
		await fireEvent.input(input, { target: { value: 'why?' } });
		expect(screen.getByTestId('tag-error').textContent).toMatch(/letters, digits/);
		await fireEvent.keyDown(input, { key: 'Enter' });
		expect(screen.queryAllByTestId('tag-chip')).toHaveLength(0);
	});
});
