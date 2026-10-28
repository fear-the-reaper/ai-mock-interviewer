import { describe, test, expect } from 'vitest';
import {
	bankFlow,
	bankSummary,
	normalisedWeights,
	parseJsonFile,
	unknownPlaceholders,
	validateBank,
	validateRubric
} from './validate';
import generalV2 from './fixtures/general-bank-v2.json';
import type { Bank } from './types';

const bank = {
	title: 'General',
	greeting: 'Hi.',
	closing: 'Bye.',
	questions: [
		{ id: 'a', text: 'Tell me about yourself.', key_points: ['x'] },
		{ id: 'b', text: 'A challenge?', key_points: [] }
	]
};
const rubric = {
	title: 'R',
	criteria: [
		{ id: 'depth', name: 'Depth', weight: 2, description: 'd' },
		{ id: 'clarity', name: 'Clarity', weight: 1, description: 'c' }
	]
};

describe('validateBank', () => {
	test('accepts a valid bank', () => {
		expect(validateBank(bank)).toEqual([]);
	});
	test('rejects missing fields, empty questions and duplicate ids', () => {
		expect(validateBank({ ...bank, greeting: '' })).toContain(
			'a bank without an intro block needs a greeting'
		);
		expect(validateBank({ ...bank, questions: [] })).toContain('at least one question is required');
		const dup = { ...bank, questions: [bank.questions[0], { ...bank.questions[1], id: 'a' }] };
		expect(validateBank(dup)).toContain('duplicate question id "a"');
		expect(validateBank('nope')).toEqual(['bank must be a JSON object']);
	});
});

describe('staged banks (intro block)', () => {
	const intro = { opening: 'Hi{name_clause}. {question_count} questions.', question: 'About you?' };
	test('accepts the general v2 sample exactly as the backend does', () => {
		expect(validateBank(generalV2)).toEqual([]);
	});
	test('greeting is optional with an intro, required without one', () => {
		const { greeting: _g, ...noGreeting } = bank;
		void _g;
		expect(validateBank({ ...noGreeting, intro })).toEqual([]);
		expect(validateBank(noGreeting)).toContain('a bank without an intro block needs a greeting');
	});
	test('intro needs opening and question; max_followups is 0–2', () => {
		expect(validateBank({ ...bank, intro: { question: 'Q?' } })).toContain(
			'intro.opening is required'
		);
		expect(validateBank({ ...bank, intro: { opening: 'Hi.' } })).toContain(
			'intro.question is required'
		);
		expect(validateBank({ ...bank, intro: { ...intro, max_followups: 3 } })).toContain(
			'intro.max_followups must be 0, 1 or 2'
		);
		expect(validateBank({ ...bank, intro: { ...intro, max_followups: 0 } })).toEqual([]);
		expect(validateBank({ ...bank, intro: 'yes' })).toContain('intro must be an object');
	});
	test('only {name_clause} and {question_count} placeholders are allowed', () => {
		expect(unknownPlaceholders('Hi{name_clause} {question_count} {name} {role} {name}')).toEqual([
			'name',
			'role'
		]);
		expect(validateBank({ ...bank, closing: 'Bye {name}.' })).toContain(
			'closing: unknown placeholder(s) {name}'
		);
		expect(validateBank({ ...bank, intro: { ...intro, question: 'Hi {first_name}?' } })).toContain(
			'intro.question: unknown placeholder(s) {first_name}'
		);
		// Same regex as the backend: uppercase braces are not placeholders.
		expect(unknownPlaceholders('{Name} {x1}')).toEqual([]);
	});
	test('summaries say whether the bank starts with an intro', () => {
		expect(bankSummary(generalV2 as Bank)).toBe('Intro + 4 questions');
		expect(bankSummary(bank as Bank)).toBe('2 questions');
		expect(bankFlow(generalV2 as Bank)).toMatch(
			/^Starts with a short introduction.*4 questions\.$/
		);
		expect(bankFlow(bank as Bank)).toBe('2 questions, no introduction.');
	});
});

describe('validateRubric', () => {
	test('accepts a valid rubric', () => {
		expect(validateRubric(rubric)).toEqual([]);
	});
	test('rejects weights at or below zero, missing description, duplicate ids', () => {
		const bad = { ...rubric, criteria: [{ ...rubric.criteria[0], weight: 0, description: '' }] };
		const errs = validateRubric(bad);
		expect(errs).toContain('criterion 1: weight must be above 0');
		expect(errs).toContain('criterion 1: description is required');
		const dup = {
			...rubric,
			criteria: [rubric.criteria[0], { ...rubric.criteria[1], id: 'depth' }]
		};
		expect(validateRubric(dup)).toContain('duplicate criterion id "depth"');
		expect(validateRubric({ title: 'R', criteria: [] })).toContain(
			'at least one criterion is required'
		);
	});
});

describe('helpers', () => {
	test('parseJsonFile reports invalid JSON', () => {
		expect(parseJsonFile('{"a":1}')).toEqual({ value: { a: 1 } });
		expect(parseJsonFile('{').error).toMatch(/invalid JSON/);
	});
	test('normalisedWeights turns 2,1 into 2/3,1/3 and ignores non-positive weights', () => {
		const w = normalisedWeights(rubric);
		expect(w.depth).toBeCloseTo(2 / 3);
		expect(w.clarity).toBeCloseTo(1 / 3);
		expect(
			normalisedWeights({ ...rubric, criteria: [{ ...rubric.criteria[0], weight: 0 }] })
		).toEqual({
			depth: 0
		});
	});
});
