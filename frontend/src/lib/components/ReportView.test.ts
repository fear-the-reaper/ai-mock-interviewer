import { describe, test, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/svelte';
import ReportView from './ReportView.svelte';
import type { InterviewRow, Report } from '../types';

const interview: InterviewRow = {
	id: 'iv-1',
	status: 'COMPLETE',
	bank_snapshot: { title: 'General interview', greeting: 'Hi', closing: 'Bye', questions: [] },
	rubric_snapshot: {
		title: 'R',
		criteria: [
			{ id: 'relevance', name: 'Relevance', weight: 2, description: '' },
			{ id: 'structure', name: 'Structure', weight: 1, description: '' }
		]
	},
	started_at: '2026-10-22T21:41:04Z',
	ended_at: '2026-10-22T21:46:05Z'
};

const report: Report = {
	interview_id: 'iv-1',
	overall_score: 2.83,
	criteria: { relevance: 3, structure: 2.5 },
	questions: [
		{
			position: 2,
			question_id: 'challenge',
			asked_text: 'Tell me about a challenge.',
			followups: ['What did you do next?'],
			result: null,
			score: null,
			metrics: null,
			status: 'ungraded',
			prompt_version: 'grade-v1'
		},
		{
			position: 1,
			question_id: 'about-you',
			asked_text: 'Tell me about yourself.',
			followups: [],
			result: {
				transcript: 'I am a backend engineer.',
				criteria: [
					{ id: 'relevance', score: 3, evidence: [], reason: 'On topic' },
					{ id: 'structure', score: 2, evidence: [], reason: 'Loose' }
				],
				covered_points: ['role'],
				missed_points: ['motivation'],
				should_have_said: ['why you want this role'],
				avoid_saying: ['listing every job']
			},
			score: 2.67,
			metrics: {
				answer_seconds: 24.9,
				words: 31,
				words_per_minute: 75,
				time_to_first_word_s: 1.2,
				fillers_per_100_words: 3.2,
				followups_needed: 0
			},
			status: 'graded',
			prompt_version: 'grade-v1'
		}
	],
	analysis: {
		summary: 'Clear but thin answers.',
		strengths: ['Calm delivery'],
		improvements: [
			{
				text: 'Add concrete results',
				how_to_fix: 'Finish each story with the outcome.',
				question_ids: ['challenge']
			}
		],
		say_more: ['numbers'],
		avoid_saying: ['I guess']
	},
	prompt_version: 'analyze-v1'
};

describe('ReportView', () => {
	test('an analyze-v3 report renders cleanly: no v4 parts, no empty headings', () => {
		render(ReportView, { interview, report });
		expect(screen.getByTestId('overall-score').textContent).toContain('2.8 / 5');
		expect(screen.getByTestId('summary').textContent).toBe('Clear but thin answers.');
		const imp = screen.getByTestId('improvements');
		expect(imp.textContent).toContain('Add concrete results');
		expect(imp.textContent).toContain('Finish each story with the outcome.'); // how_to_fix
		expect(imp.textContent).not.toContain('You said');
		expect(imp.textContent).not.toContain('A stronger version');
		expect(imp.textContent).not.toContain('New this attempt');
		expect(imp.textContent).toContain('Question 2');
		// rows in position order; the first is open
		const cards = screen.getAllByTestId('question-card');
		expect(cards[0].textContent).toContain('Tell me about yourself.');
		expect(screen.getByTestId('metrics').textContent).toContain('75 words a minute');
		expect(cards[1].textContent).not.toContain('Follow-up asked');
		// no delivery_summary: plain averages, no judgement
		expect(screen.getByTestId('delivery').textContent).toContain('75 wpm');
		expect(screen.queryByTestId('practise-next')).toBeNull();
		expect(screen.queryByTestId('cancelled-banner')).toBeNull();
		// no tracking (older backend) and no interview summary: neither block shows
		expect(screen.queryByTestId('tracking')).toBeNull();
		expect(screen.queryByTestId('interview-summary')).toBeNull();
		// headings present only with content
		const headings = screen.getAllByRole('heading').map((h) => h.textContent);
		expect(headings).toEqual([
			'General interview',
			'Areas to improve',
			'Add concrete results',
			'What went well',
			'Say more of · say less of',
			'Scores',
			'How you sounded',
			'Question by question'
		]);
	});

	test('a v4 report with tracking: the sections in the prototype order', async () => {
		const tl = (id: string, day: number, score: number, current = false) => ({
			session_id: id,
			ended_at: `2026-10-${day}T21:46:05Z`,
			interview_id: 7,
			title: 'General interview',
			overall_score: score,
			current
		});
		const v4: Report = {
			...report,
			session_id: 'iv-1',
			interview_summary: 'You talked about a migration you led.',
			tracking: {
				sessions_compared: 1,
				interviews_compared: 1,
				timeline: [tl('old', 20, 2.4), tl('iv-1', 22, 2.83, true)],
				improved: [],
				not_improved: [
					{
						id: 'old:0',
						area: 'Add concrete results',
						status: 'open',
						detail: 'Came up in 2 of 2 sessions. See area 1 below.',
						evidence: null,
						seen: 2,
						of: 2,
						interviews: 1,
						session_ids: ['old', 'iv-1'],
						improvement_index: 0,
						first_seen: '',
						last_seen: ''
					}
				],
				new: []
			},
			prompt_version: 'analyze-v4',
			deltas: {
				overall: { vs_previous: 0.4, vs_first: 0.8 },
				criteria: { relevance: { vs_previous: 0.6, vs_first: 1 } }
			},
			progress: {
				summary: 'Your answers now name a situation every time.',
				improved: [],
				unchanged: [],
				addressed_previous_improvements: []
			},
			analysis: {
				...report.analysis,
				improvements: [
					{
						...report.analysis.improvements[0],
						why: 'The impact is unclear.',
						quote: 'It was fine.',
						steps: ['Close with one number.', 'Say what you would change.'],
						stronger_version: 'We cut p95 from 900 to 240 ms.',
						status: 'improving'
					}
				],
				criterion_notes: { relevance: 'Every answer named a real situation.' },
				question_notes: { 'about-you': 'Clear role; no motivation.' }
			},
			delivery_summary: {
				words_per_minute: { value: 141, band: 'good', good_min: 130, good_max: 160 },
				fillers_per_100_words: { value: 4.1, band: 'watch', good_min: null, good_max: 3 },
				average_answer_seconds: { value: 51, band: 'good', good_min: 45, good_max: 90 },
				time_to_first_word_s: { value: 1.6, band: 'good', good_min: null, good_max: 3 },
				followups_needed: { value: 1, of: 2, band: 'good' }
			},
			practise_next: [
				{ question_id: 9, text: 'Tell me about a stakeholder.', tags: ['conflict'], targets: 0 }
			]
		};
		render(ReportView, {
			interview,
			report: v4,
			againHref: '/interviews/7',
			persona: 'Maya, hiring manager. Warm.',
			progress: [
				{ session_id: 'old', ended_at: '2026-10-20T10:00:00Z', overall_score: 2.4, criteria: {} },
				{ session_id: 'iv-1', ended_at: '2026-10-22T21:46:05Z', overall_score: 2.83, criteria: {} }
			]
		});
		expect(screen.getByText('+0.4 since last attempt')).toBeTruthy();
		expect(screen.getByText(/with Maya, hiring manager/)).toBeTruthy();
		expect(screen.getByText('Attempt 2')).toBeTruthy();
		const imp = screen.getByTestId('improvements').textContent ?? '';
		for (const t of [
			'Improved since last time',
			'The impact is unclear.',
			'“It was fine.”',
			'Close with one number.',
			'“We cut p95 from 900 to 240 ms.”'
		])
			expect(imp).toContain(t);
		expect(screen.getByTestId('scores').textContent).toContain(
			'Every answer named a real situation.'
		);
		expect(screen.getByTestId('scores').textContent).toContain('+0.6');
		expect(screen.getByTestId('delivery').textContent).toContain('Comfortable (130–160)');
		expect(screen.getAllByTestId('question-card')[0].textContent).toContain(
			'Clear role; no motivation.'
		);
		expect(screen.getByTestId('practise-next').textContent).toContain('Conflict · targets area 1');
		expect(screen.getByTestId('take-again').getAttribute('href')).toBe('/interviews/7');
		// What you talked about, under the verdict; spoken feedback stays out
		expect(screen.getByTestId('interview-summary').textContent).toContain(
			'You talked about a migration you led.'
		);
		expect(screen.queryByText('What your interviewer said')).toBeNull();
		// progress across sessions, with the old per-interview section gone
		expect(screen.getByTestId('tracking-compared').textContent).toContain(
			'your one earlier session'
		);
		expect(screen.getByTestId('tracking-row').textContent).toContain('See area 1 below.');
		expect(screen.queryByTestId('progress-section')).toBeNull();
		const order = Array.from(document.querySelectorAll('[data-testid]')).map((e) =>
			e.getAttribute('data-testid')
		);
		const at = (id: string) => order.indexOf(id);
		expect(at('overall-score')).toBeLessThan(at('summary'));
		expect(at('summary')).toBeLessThan(at('interview-summary'));
		expect(at('interview-summary')).toBeLessThan(at('tracking'));
		expect(at('tracking')).toBeLessThan(at('improvements'));
		expect(at('improvements')).toBeLessThan(at('scores'));
		expect(at('scores')).toBeLessThan(at('delivery'));
		expect(at('delivery')).toBeLessThan(at('question-list'));
		expect(at('question-list')).toBeLessThan(at('practise-next'));
		expect(screen.getByTestId('progress-text').textContent).toContain('name a situation');
	});

	test('a cancelled attempt says so above the rest', () => {
		render(ReportView, { interview: { ...interview, status: 'CANCELLED' }, report });
		expect(screen.getByTestId('cancelled-banner').textContent).toMatch(/cancelled/);
	});

	test('an ungraded question is flagged when opened', async () => {
		render(ReportView, { interview, report });
		const cards = screen.getAllByTestId('question-card');
		await fireEvent.click(cards[1].querySelector('button')!);
		expect(screen.getByTestId('ungraded-flag')).toBeTruthy();
		expect(cards[1].textContent).toContain('Follow-up asked: “What did you do next?”');
	});

	test('AMI-64: a typed interview’s report ends with the questions to ask; others have none', async () => {
		const { library } = await import('../library');
		const spy = vi
			.spyOn(library, 'listAskQuestions')
			.mockResolvedValue([
				{ id: 1, text: 'What do residents do outside work?', who: ['resident-interview'] }
			]);
		const { unmount } = render(ReportView, { interview, report, askType: 'resident-interview' });
		const box = await screen.findByTestId('ask-questions');
		expect(spy).toHaveBeenCalledWith('resident-interview');
		expect(box.textContent).toContain('Questions you could ask the residents');
		unmount();
		spy.mockClear();
		render(ReportView, { interview, report });
		expect(screen.queryByTestId('report-ask')).toBeNull();
		expect(spy).not.toHaveBeenCalled();
		spy.mockRestore();
	});
});
