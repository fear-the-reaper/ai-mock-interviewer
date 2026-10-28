// Interview history on the signed-in home page (AMI-35): pure helpers over `GET /api/interviews`.
import { fmtScore } from './report';
import type { InterviewListRow, InterviewStatus } from './types';

export const PAGE_SIZE = 20;

/** Statuses whose report page has something to show (full report or the partial view). */
const REPORT_STATUSES: ReadonlySet<InterviewStatus> = new Set(['COMPLETE', 'CANCELLED', 'ABORTED']);
export const hasReport = (r: InterviewListRow) => REPORT_STATUSES.has(r.status);

export const statusLabel: Record<InterviewStatus, string> = {
	COMPLETE: 'Complete',
	CANCELLED: 'Cancelled',
	ABORTED: 'Ended early',
	FAILED: 'Failed',
	IN_PROGRESS: 'In progress',
	ANALYZING: 'Preparing report'
};

/** `/sessions?limit=…[&interview_id=…][&before=…]`, the API's keyset pagination. */
export function historyPath(
	limit: number,
	before?: string | null,
	opts: { interviewId?: number | string } = {}
): string {
	const q = new URLSearchParams({ limit: String(limit) });
	if (opts.interviewId !== undefined) q.set('interview_id', String(opts.interviewId));
	if (before) q.set('before', before);
	return `/sessions?${q}`;
}

/** Cursor for the next page, or null when this page was the last one. */
export function nextCursor(page: InterviewListRow[], limit: number): string | null {
	return page.length < limit ? null : (page[page.length - 1]?.started_at ?? null);
}

/** Appends a page, dropping any row already shown (a row can straddle a page boundary). */
export function appendPage(rows: InterviewListRow[], page: InterviewListRow[]): InterviewListRow[] {
	const seen = new Set(rows.map((r) => r.id));
	return [...rows, ...page.filter((r) => !seen.has(r.id))];
}

/** "3.4 / 5" for a completed interview with a report, otherwise an em dash. */
export const scoreText = (r: InterviewListRow): string =>
	r.status === 'COMPLETE' && typeof r.overall_score === 'number'
		? `${fmtScore(r.overall_score)} / 5`
		: '—';
