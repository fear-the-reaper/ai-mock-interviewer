import { describe, test, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/svelte';
import AskQuestions from './AskQuestions.svelte';
import { clientLog } from '../clientlog';

const CHAIR = [
	{ id: 65, text: 'Where do you see the department in five years?', who: ['chair-interview'] },
	{
		id: 66,
		text: 'How do residents shape the program’s direction?',
		who: ['pd-interview', 'chair-interview']
	}
];
const lastLog = () => clientLog.recent().at(-1);

describe('Questions you could ask (AMI-64)', () => {
	beforeEach(() => clientLog.reset());

	test('fetches by the interview type and lists them, collapsed; two items look like a list', async () => {
		const load = vi.fn(async () => CHAIR);
		render(AskQuestions, { type: 'chair-interview', load });
		const box = await screen.findByTestId('ask-questions');
		expect(load).toHaveBeenCalledWith('chair-interview');
		expect(box.querySelector('summary')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'Questions you could ask the chair 2'
		);
		expect((box as HTMLDetailsElement).open).toBe(false);
		expect(screen.getAllByTestId('ask-question').map((li) => li.textContent)).toEqual([
			CHAIR[0].text,
			CHAIR[1].text
		]);
		expect(lastLog()).toMatchObject({ area: 'page', msg: 'questions to ask (chair-interview): 2' });
	});

	test('nothing shows when the call fails, and the client log says why', async () => {
		const load = vi.fn(async () => {
			throw new Error('500: boom');
		});
		render(AskQuestions, { type: 'pd-interview', load });
		await waitFor(() => expect(lastLog()?.level).toBe('warn'));
		expect(screen.queryByTestId('ask-questions')).toBeNull();
		expect(lastLog()?.msg).toBe(
			'questions to ask (pd-interview) unavailable, hidden: Error: 500: boom'
		);
	});

	test('nothing shows when there are none', async () => {
		render(AskQuestions, { type: 'faculty-interview', load: vi.fn(async () => []) });
		await waitFor(() =>
			expect(lastLog()?.msg).toBe('questions to ask (faculty-interview): none, the list is hidden')
		);
		expect(screen.queryByTestId('ask-questions')).toBeNull();
	});
});
