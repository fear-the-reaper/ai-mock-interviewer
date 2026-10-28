import { describe, test, expect } from 'vitest';
import { diffRubric, editProblems } from './rubric-edit';
import type { Rubric } from './types';

const original: Rubric = {
	title: 'R',
	criteria: [
		{ id: 'depth', name: 'Depth', weight: 2, description: 'd' },
		{ id: 'clarity', name: 'Clarity', weight: 1, description: 'c' }
	]
};

describe('diffRubric', () => {
	test('is empty when nothing changed', () => {
		expect(diffRubric(original, structuredClone(original))).toEqual([]);
	});
	test('emits only the changed fields per criterion', () => {
		const edited = structuredClone(original);
		edited.criteria[0].weight = 3;
		edited.criteria[1].description = 'clear and concise';
		edited.criteria[1].name = 'Communication';
		expect(diffRubric(original, edited)).toEqual([
			{ id: 'depth', weight: 3 },
			{ id: 'clarity', name: 'Communication', description: 'clear and concise' }
		]);
	});
	test('ignores criteria that are not in the original (ids cannot change)', () => {
		const edited = structuredClone(original);
		edited.criteria[0].id = 'renamed';
		expect(diffRubric(original, edited)).toEqual([]);
	});
});

describe('editProblems', () => {
	test('blocks non-positive or empty weights and blank text', () => {
		const edited = structuredClone(original);
		edited.criteria[0].weight = 0;
		edited.criteria[1].name = ' ';
		expect(editProblems(edited)).toEqual([
			'depth: weight must be above 0',
			'clarity: name is required'
		]);
	});
	test('passes a valid edit', () => {
		expect(editProblems(original)).toEqual([]);
	});
});
