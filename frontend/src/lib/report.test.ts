import { describe, test, expect } from 'vitest';
import { criterionBars, deliverySummary, fmtScore, sortByPosition } from './report';
import type { QuestionResult, Rubric } from './types';

const rubric: Rubric = {
	title: 'R',
	criteria: [
		{ id: 'depth', name: 'Depth', weight: 2, description: '' },
		{ id: 'clarity', name: 'Clarity', weight: 1, description: '' },
		{ id: 'extra', name: 'Extra', weight: 1, description: '' }
	]
};
const q = (position: number, metrics: QuestionResult['metrics']): QuestionResult => ({
	position,
	question_id: `q${position}`,
	asked_text: 'x',
	followups: [],
	result: null,
	score: null,
	metrics,
	status: 'graded',
	prompt_version: null
});

describe('report helpers', () => {
	test('fmtScore', () => {
		expect(fmtScore(2.75)).toBe('2.8');
		expect(fmtScore(null)).toBe('–');
	});
	test('criterionBars keeps rubric order, shares and missing scores', () => {
		const bars = criterionBars(rubric, { depth: 3.5, clarity: 2 });
		expect(bars.map((b) => b.id)).toEqual(['depth', 'clarity', 'extra']);
		expect(bars[0].share).toBeCloseTo(0.5);
		expect(bars[2].score).toBeNull();
	});
	test('sortByPosition', () => {
		expect(sortByPosition([q(3, null), q(1, null)]).map((x) => x.position)).toEqual([1, 3]);
	});
	test('deliverySummary averages over questions with metrics', () => {
		const s = deliverySummary([
			q(1, {
				answer_seconds: 10,
				words: 30,
				words_per_minute: 120,
				time_to_first_word_s: 1,
				fillers_per_100_words: 2,
				followups_needed: 1
			}),
			q(2, {
				answer_seconds: 20,
				words: 60,
				words_per_minute: 160,
				time_to_first_word_s: null,
				fillers_per_100_words: 4,
				followups_needed: 0
			}),
			q(3, null)
		]);
		expect(s).toEqual({
			questions: 2,
			answer_seconds: 15,
			words_per_minute: 140,
			fillers_per_100_words: 3,
			time_to_first_word_s: 1,
			followups_needed: 1
		});
		expect(deliverySummary([q(1, null)])).toBeNull();
	});
});

describe('redesigned report: v4 fields and v3 fallbacks', async () => {
	const { improvementsView, deliveryView, fmtDuration, practiseWhy, seenIn } =
		await import('./report');
	const qs = [1, 2, 3, 4].map((p) => ({ ...q(p, null), question_id: String(p) }));
	const base = {
		interview_id: 's',
		overall_score: 3.4,
		criteria: {},
		questions: qs,
		prompt_version: 'analyze-v4'
	};
	const v3improvement = {
		text: 'Add results',
		how_to_fix: 'End with a number.',
		question_ids: ['2']
	};

	test('seen in: one, several or all questions; unknown ids are dropped', () => {
		expect(seenIn(['2'], qs)).toBe('Question 2');
		expect(seenIn(['4', '1'], qs)).toBe('Questions 1 and 4');
		expect(seenIn(['1', '2', '4'], qs)).toBe('Questions 1, 2 and 4');
		expect(seenIn(['1', '2', '3', '4'], qs)).toBe('All questions');
		expect(seenIn(['nope'], qs)).toBe('');
	});

	test('a v4 improvement shows why, the quote, steps, a stronger version and its status', () => {
		const r = {
			...base,
			deltas: { overall: { vs_previous: 0.4, vs_first: 0.8 }, criteria: {} },
			analysis: {
				summary: '',
				strengths: [],
				say_more: [],
				avoid_saying: [],
				improvements: [
					{
						...v3improvement,
						why: 'The impact is unclear.',
						quote: 'It was not bad.',
						steps: ['Close with one number.', ' '],
						stronger_version: 'We moved 14 hospitals.',
						status: 'repeated' as const
					},
					{ ...v3improvement, text: 'Second', status: 'new' as const },
					{ ...v3improvement, text: 'Third' },
					{ ...v3improvement, text: 'Fourth is dropped' }
				]
			}
		};
		const [a, b, c, ...rest] = improvementsView(r);
		expect(rest).toEqual([]);
		expect(a).toMatchObject({
			n: 1,
			seen: 'Question 2',
			statusLabel: 'Last time’s advice, partly taken up',
			why: 'The impact is unclear.',
			quote: 'It was not bad.',
			steps: ['Close with one number.'],
			better: 'We moved 14 hospitals.'
		});
		expect(b.statusLabel).toBe('New this attempt'); // there is a previous attempt
		expect(c.status).toBeNull();
	});

	test('a v3 improvement falls back to how_to_fix and hides the rest', () => {
		const r = {
			...base,
			analysis: {
				summary: '',
				strengths: [],
				say_more: [],
				avoid_saying: [],
				improvements: [{ ...v3improvement, status: 'new' as const }]
			}
		};
		const [a] = improvementsView(r);
		expect(a.steps).toEqual(['End with a number.']);
		expect(a.why).toBe('');
		expect(a.quote).toBe('');
		expect(a.better).toBe('');
		expect(a.status).toBeNull(); // "new" means nothing on a first attempt
	});

	test('How you sounded: values with judgements from delivery_summary', () => {
		const r = {
			...base,
			analysis: { summary: '', strengths: [], say_more: [], avoid_saying: [], improvements: [] },
			delivery_summary: {
				words_per_minute: { value: 141.2, band: 'good' as const, good_min: 130, good_max: 160 },
				fillers_per_100_words: { value: 4.1, band: 'watch' as const, good_min: null, good_max: 3 },
				average_answer_seconds: { value: 31, band: 'watch' as const, good_min: 45, good_max: 90 },
				time_to_first_word_s: { value: 1.6, band: 'good' as const, good_min: null, good_max: 3 },
				followups_needed: { value: 3, of: 4, band: 'watch' as const }
			}
		};
		expect(deliveryView(r).map((d) => `${d.label}: ${d.value} · ${d.note} (${d.tone})`)).toEqual([
			'Speaking pace: 141 wpm · Comfortable (130–160) (good)',
			'Filler words: 4.1 · per 100 words, aim under 3 (watch)',
			'Average answer: 31 s · Short, aim for 45–90 s (watch)',
			'Time to first word: 1.6 s · Natural (good)',
			'Follow-ups needed: 3 of 4 · Answers often missed a key part (watch)'
		]);
	});

	test('without delivery_summary: plain averages, no judgement; nothing without metrics', () => {
		const withMetrics = {
			...base,
			questions: [
				q(1, {
					answer_seconds: 72,
					words: 160,
					words_per_minute: 138,
					time_to_first_word_s: 1.5,
					fillers_per_100_words: 2,
					followups_needed: 1
				})
			],
			analysis: { summary: '', strengths: [], say_more: [], avoid_saying: [], improvements: [] }
		};
		const d = deliveryView(withMetrics);
		expect(d.map((x) => x.value)).toEqual(['138 wpm', '2', '1 min 12 s', '1.5 s', '1']);
		expect(d.every((x) => x.tone === 'none')).toBe(true);
		expect(deliveryView({ ...withMetrics, questions: qs })).toEqual([]);
	});

	test('durations and the Practise next reason', () => {
		expect(fmtDuration(34)).toBe('34 s');
		expect(fmtDuration(72)).toBe('1 min 12 s');
		expect(fmtDuration(120)).toBe('2 min');
		expect(fmtDuration(null)).toBe('–');
		expect(practiseWhy(['teamwork', 'conflict'], 1)).toBe('Teamwork · targets area 2');
		expect(practiseWhy([], null)).toBe('');
	});
});
