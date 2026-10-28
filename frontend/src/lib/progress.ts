// Progression across attempts of one interview (docs/wave10-product.md §5). Scores and deltas
// come from the backend; this module only arranges them for the chart and the text.
import type { ProgressPoint } from './library';
import type { Deltas, Delta, Report, Rubric } from './types';

export const SCORE_MIN = 1;
export const SCORE_MAX = 5;

/** Attempts with an overall score, oldest first (the API order). */
export const scoredPoints = (points: ProgressPoint[]) =>
	points.filter((p) => typeof p.overall_score === 'number');

/** The report's summary of what was discussed, wherever analyze-v3 put it. */
export const interviewSummary = (r: Report): string =>
	(r.interview_summary ?? r.analysis.interview_summary ?? '').trim();

export const progressText = (r: Report) => r.progress ?? r.analysis.progress ?? null;

function delta(values: (number | null)[], at: number): Delta {
	const cur = values[at];
	const prev = at > 0 ? values[at - 1] : null;
	const first = at > 0 ? values[0] : null;
	const d = (a: number | null) =>
		typeof cur === 'number' && typeof a === 'number' ? Math.round((cur - a) * 100) / 100 : null;
	return { vs_previous: d(prev), vs_first: d(first) };
}

/**
 * Deltas for the attempt `currentId`: the report's own (backend-computed) when present, else
 * the plain differences between the backend's scores in the progress series.
 */
export function deltasFor(
	report: Report,
	points: ProgressPoint[],
	currentId: string,
	rubric: Rubric
): Deltas | null {
	if (report.deltas) return report.deltas;
	const at = points.findIndex((p) => p.session_id === currentId);
	if (at <= 0) return null;
	const overall = delta(
		points.map((p) => p.overall_score),
		at
	);
	const criteria: Record<string, Delta> = {};
	for (const c of rubric.criteria)
		criteria[c.id] = delta(
			points.map((p) => p.criteria?.[c.id] ?? null),
			at
		);
	return { overall, criteria };
}

/** "+0.4", "−0.3", "±0.0", or "—" when unknown. */
export function fmtDelta(n: number | null | undefined): string {
	if (typeof n !== 'number') return '—';
	if (Math.abs(n) < 0.05) return '±0.0';
	return `${n > 0 ? '+' : '−'}${Math.abs(n).toFixed(1)}`;
}

/** Plain-language direction for screen readers and the arrow glyph. */
export function deltaWord(n: number | null | undefined): 'up' | 'down' | 'same' | 'unknown' {
	if (typeof n !== 'number') return 'unknown';
	if (Math.abs(n) < 0.05) return 'same';
	return n > 0 ? 'up' : 'down';
}

// ---- chart geometry ----

export interface ChartGeom {
	width: number;
	height: number;
	pad: { top: number; right: number; bottom: number; left: number };
}

export function xAt(i: number, n: number, g: ChartGeom): number {
	const inner = g.width - g.pad.left - g.pad.right;
	return n <= 1 ? g.pad.left + inner / 2 : g.pad.left + (inner * i) / (n - 1);
}

export function yAt(score: number, g: ChartGeom): number {
	const inner = g.height - g.pad.top - g.pad.bottom;
	const t = (Math.min(SCORE_MAX, Math.max(SCORE_MIN, score)) - SCORE_MIN) / (SCORE_MAX - SCORE_MIN);
	return g.pad.top + inner * (1 - t);
}

/** SVG path through the scored values; gaps (null) break the line. */
export function linePath(values: (number | null)[], g: ChartGeom): string {
	let d = '';
	let pen = false;
	values.forEach((v, i) => {
		if (typeof v !== 'number') {
			pen = false;
			return;
		}
		d += `${pen ? 'L' : 'M'}${xAt(i, values.length, g).toFixed(1)},${yAt(v, g).toFixed(1)}`;
		pen = true;
	});
	return d;
}

/** Index of the attempt nearest a pointer x (the crosshair snaps to it). */
export function nearestIndex(px: number, n: number, g: ChartGeom): number {
	let best = 0;
	let bestD = Infinity;
	for (let i = 0; i < n; i++) {
		const d = Math.abs(xAt(i, n, g) - px);
		if (d < bestD) {
			best = i;
			bestD = d;
		}
	}
	return best;
}

export const fmtShortDate = (iso: string | null) =>
	iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
