import { describe, test, expect } from 'vitest';
import {
	addTag,
	cleanQuestion,
	criterionId,
	move,
	normalizeTag,
	suggestTags,
	tagProblem,
	validateInterview,
	validateQuestion,
	withIds,
	LIMITS
} from './builder';
import { tagCounts } from './filters';

describe('tags', () => {
	test('normalise to lowercase with single spaces; mirror the backend character rule', () => {
		expect(normalizeTag('  System   Design ')).toBe('system design');
		expect(tagProblem('c++')).toBeNull();
		expect(tagProblem('c#/.net & r-d_2')).toBeNull();
		expect(tagProblem('über-tag')).toBeNull();
		expect(tagProblem('why?')).toMatch(/letters, digits/);
		expect(tagProblem('-leading')).toMatch(/letters, digits/);
		expect(tagProblem('x'.repeat(31))).toMatch(/30/);
		expect(tagProblem('')).toBeNull();
	});
	test('addTag ignores duplicates, invalid tags and the 11th tag', () => {
		expect(addTag(['a'], 'A')).toEqual(['a']);
		expect(addTag(['a'], 'why?')).toEqual(['a']);
		const ten = Array.from({ length: 10 }, (_, i) => `t${i}`);
		expect(addTag(ten, 'more')).toBe(ten);
		expect(tagProblem('more', ten)).toMatch(/At most 10/);
		expect(addTag([], ' Behavioural ')).toEqual(['behavioural']);
	});
	test('counts and suggestions from tags in use', () => {
		const rows = [
			{ tags: ['behavioural', 'general'] },
			{ tags: ['behavioural'] },
			{ tags: ['backend'] }
		];
		expect(tagCounts(rows)).toEqual([
			{ tag: 'behavioural', count: 2 },
			{ tag: 'backend', count: 1 },
			{ tag: 'general', count: 1 }
		]);
		const known = tagCounts(rows).map((t) => t.tag);
		expect(suggestTags(known, 'b', [])).toEqual(['behavioural', 'backend']);
		expect(suggestTags(known, 'ral', [])).toEqual(['behavioural', 'general']);
		expect(suggestTags(known, '', ['behavioural'])).toEqual(['backend', 'general']);
	});
});

describe('questions and interviews', () => {
	test('question limits; cleaning trims, drops empty key points and normalises tags', () => {
		expect(validateQuestion({ question: ' ', key_points: [], tags: [] }).question).toBeTruthy();
		expect(
			validateQuestion({ question: 'Q?', key_points: Array(9).fill('p'), tags: [] }).key_points
		).toMatch(/8/);
		expect(
			validateQuestion({ question: 'Q?', key_points: ['x'.repeat(201)], tags: [] }).key_points
		).toMatch(/200/);
		expect(
			cleanQuestion({ question: ' Q? ', key_points: [' a ', '', ' '], tags: ['B', 'b'] })
		).toEqual({
			question: 'Q?',
			key_points: ['a'],
			tags: ['b']
		});
	});
	test('interview: title, persona ≤ 600, 1–15 unique questions, a rubric', () => {
		const ok = {
			title: 'T',
			interviewer_persona: '',
			question_ids: [1, 2],
			rubric_id: 'r',
			tags: []
		};
		expect(validateInterview(ok)).toEqual({});
		const bad = validateInterview({
			title: ' ',
			interviewer_persona: 'x'.repeat(601),
			question_ids: [],
			rubric_id: '',
			tags: []
		});
		expect(Object.keys(bad).sort()).toEqual([
			'interviewer_persona',
			'question_ids',
			'rubric_id',
			'title'
		]);
		expect(validateInterview({ ...ok, question_ids: [1, 1] }).question_ids).toMatch(/once/);
		expect(
			validateInterview({
				...ok,
				question_ids: Array.from({ length: LIMITS.maxQuestions + 1 }, (_, i) => i)
			}).question_ids
		).toMatch(/15/);
	});
	test('move reorders and ignores out-of-range moves', () => {
		expect(move([1, 2, 3], 0, 2)).toEqual([2, 3, 1]);
		expect(move([1, 2, 3], 2, 1)).toEqual([1, 3, 2]);
		const same = [1, 2];
		expect(move(same, 0, 5)).toBe(same);
	});
});

describe('rubric form ids', () => {
	test('ids come from names, stay unique, and existing ids are kept', () => {
		expect(criterionId('Technical depth!', [])).toBe('technical-depth');
		expect(criterionId('Depth', ['depth'])).toBe('depth-2');
		expect(criterionId('   ', [])).toBe('criterion');
		expect(
			withIds({
				title: ' R ',
				criteria: [
					{ id: 'depth', name: 'Depth', weight: 2, description: ' d ' },
					{ id: '', name: 'Depth', weight: 1, description: 'x' }
				]
			})
		).toEqual({
			title: 'R',
			criteria: [
				{ id: 'depth', name: 'Depth', weight: 2, description: 'd' },
				{ id: 'depth-2', name: 'Depth', weight: 1, description: 'x' }
			]
		});
	});
});
