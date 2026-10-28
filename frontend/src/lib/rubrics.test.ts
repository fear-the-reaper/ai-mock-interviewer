import { describe, test, expect } from 'vitest';
import { shares, stepWeight, usedByLine, workedExample } from './rubrics';

describe('rubric editor helpers', () => {
	test('weights step by one within 1 to 5; fractions snap to whole steps', () => {
		expect(stepWeight(3, 1)).toBe(4);
		expect(stepWeight(5, 1)).toBe(5);
		expect(stepWeight(1, -1)).toBe(1);
		expect(stepWeight(1.5, 1)).toBe(2);
		expect(stepWeight(1.5, -1)).toBe(1);
	});

	test('shares are each weight over the total, in whole percents', () => {
		expect(shares([{ weight: 3 }, { weight: 2 }, { weight: 2 }, { weight: 1 }])).toEqual([
			38, 25, 25, 13
		]);
		expect(shares([])).toEqual([]);
	});

	test('the worked example is the weighted average of sample scores', () => {
		const ex = workedExample([
			{ name: 'Technical depth', weight: 3 },
			{ name: 'Problem solving', weight: 2 },
			{ name: 'Communication', weight: 2 },
			{ name: '', weight: 1 }
		]);
		expect(ex.text).toBe(
			'4 on Technical depth, 3 on Problem solving, 5 on Communication, 3 on Untitled'
		);
		// (4×3 + 3×2 + 5×2 + 3×1) / 8 = 31 / 8
		expect(ex.score).toBe('3.9');
	});

	test('"Used by" names one or two interviews, counts more', () => {
		expect(usedByLine([])).toBe('Not used by any interview yet');
		expect(usedByLine(['A'])).toBe('Used by A');
		expect(usedByLine(['A', 'B'])).toBe('Used by A and B');
		expect(usedByLine(['A', 'B', 'C'])).toBe('Used by 3 interviews');
	});
});
