// Display helpers for the Rubrics editor (docs/design/prototype/Rubrics.dc.html). The backend does
// the real scoring; these only show the weights' shares and work a sample example.
import type { Criterion } from './types';

export const WEIGHT_MIN = 1;
export const WEIGHT_MAX = 5;

/** − and + move a weight one whole step within 1–5 (an older fractional weight snaps to a whole one). */
export function stepWeight(w: number, dir: 1 | -1): number {
	const next = dir > 0 ? Math.floor(w) + 1 : Math.ceil(w) - 1;
	return Math.max(WEIGHT_MIN, Math.min(WEIGHT_MAX, next));
}

/** Each criterion's share of the overall score, as whole percents. */
export function shares(criteria: Pick<Criterion, 'weight'>[]): number[] {
	const total = criteria.reduce((s, c) => s + (c.weight > 0 ? c.weight : 0), 0);
	return criteria.map((c) => (total > 0 ? Math.round((Math.max(0, c.weight) / total) * 100) : 0));
}

const SAMPLE = [4, 3, 5, 3, 4, 2, 5];

/** "How the score is worked out": sample scores on each criterion and the weighted average. */
export function workedExample(criteria: Pick<Criterion, 'name' | 'weight'>[]): {
	text: string;
	score: string;
} {
	const total = criteria.reduce((s, c) => s + Math.max(0, c.weight), 0);
	const parts = criteria.map((c, i) => ({
		name: c.name.trim() || 'Untitled',
		score: SAMPLE[i % SAMPLE.length],
		weight: Math.max(0, c.weight)
	}));
	const score = total > 0 ? parts.reduce((s, p) => s + p.score * p.weight, 0) / total : 0;
	return {
		text: parts.map((p) => `${p.score} on ${p.name}`).join(', '),
		score: score.toFixed(1)
	};
}

/** "Used by A and B" / "Used by 3 interviews" / "Not used by any interview yet". */
export function usedByLine(titles: string[]): string {
	if (titles.length === 0) return 'Not used by any interview yet';
	if (titles.length === 1) return `Used by ${titles[0]}`;
	if (titles.length === 2) return `Used by ${titles[0]} and ${titles[1]}`;
	return `Used by ${titles.length} interviews`;
}
