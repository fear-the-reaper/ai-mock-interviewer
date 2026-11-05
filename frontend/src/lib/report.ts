// Pure helpers for the report page (backend does all scoring; these only format and average).
import { tagLabel } from './tags';
import type {
	DeliveryBands,
	DeliveryMetrics,
	Improvement,
	ImprovementStatus,
	QuestionResult,
	Report as ReportT,
	Rubric
} from './types';

export const fmtScore = (s: number | null | undefined): string =>
	s === null || s === undefined || Number.isNaN(s) ? '–' : s.toFixed(1);

export const fmt1 = (n: number | null | undefined): string =>
	n === null || n === undefined ? '–' : (Math.round(n * 10) / 10).toString();

export interface CriterionBar {
	id: string;
	name: string;
	score: number | null;
	share: number;
}

/** One bar per rubric criterion, in rubric order, with the report's average for it. */
export function criterionBars(rubric: Rubric, scores: Record<string, number>): CriterionBar[] {
	const total = rubric.criteria.reduce((s, c) => s + c.weight, 0);
	return rubric.criteria.map((c) => ({
		id: c.id,
		name: c.name,
		score: c.id in scores ? scores[c.id] : null,
		share: total > 0 ? c.weight / total : 0
	}));
}

export const sortByPosition = (qs: QuestionResult[]): QuestionResult[] =>
	[...qs].sort((a, b) => a.position - b.position);

export interface DeliverySummary {
	questions: number;
	answer_seconds: number;
	words_per_minute: number;
	fillers_per_100_words: number;
	time_to_first_word_s: number | null;
	followups_needed: number;
}

/** Averages across questions that have metrics (graded answers). */
export function deliverySummary(qs: QuestionResult[]): DeliverySummary | null {
	const ms = qs.map((q) => q.metrics).filter((m): m is DeliveryMetrics => m !== null);
	if (ms.length === 0) return null;
	const avg = (f: (m: DeliveryMetrics) => number | null) => {
		const vals = ms.map(f).filter((v): v is number => v !== null);
		return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
	};
	return {
		questions: ms.length,
		answer_seconds: avg((m) => m.answer_seconds) ?? 0,
		words_per_minute: avg((m) => m.words_per_minute) ?? 0,
		fillers_per_100_words: avg((m) => m.fillers_per_100_words) ?? 0,
		time_to_first_word_s: avg((m) => m.time_to_first_word_s),
		followups_needed: ms.reduce((s, m) => s + m.followups_needed, 0)
	};
}

export const statusCopy: Record<string, string> = {
	CANCELLED:
		'This interview was cancelled after two minutes of silence. Scores below cover the questions that were answered.',
	ABORTED: 'This interview was ended early. Scores below cover the questions that were graded.',
	FAILED:
		'This interview stopped because of a system error. Scores below cover the questions that were graded.'
};

// ---- the redesigned report (docs/design/prototype/Report.dc.html, AMI-42/43) ----
// Older reports (analyze-v3) have none of the v4 fields; every helper below returns empty
// strings or lists for them, and the page hides what is empty: never a heading with nothing under it.

/** "Question 2", "Questions 1 and 4", "Questions 1, 2 and 4", "All questions"; "" when unknown. */
export function seenIn(questionIds: string[], questions: QuestionResult[]): string {
	const pos = [
		...new Set(
			questionIds
				.map((id) => questions.find((q) => q.question_id === id)?.position)
				.filter((p): p is number => typeof p === 'number')
		)
	].sort((a, b) => a - b);
	if (!pos.length) return '';
	if (questions.length > 2 && pos.length === questions.length) return 'All questions';
	if (pos.length === 1) return `Question ${pos[0]}`;
	return `Questions ${pos.slice(0, -1).join(', ')} and ${pos.at(-1)}`;
}

export const STATUS_LABEL: Record<ImprovementStatus, string> = {
	new: 'New this attempt',
	repeated: 'Last time’s advice, partly taken up',
	improving: 'Improved since last time'
};

export interface ImprovementView {
	n: number;
	title: string;
	seen: string;
	status: ImprovementStatus | null;
	statusLabel: string;
	why: string;
	quote: string;
	/** v4 steps; on v3 the single how_to_fix line. */
	steps: string[];
	better: string;
}

/**
 * Areas to improve, at most 3. The status only shows when it says something: "New this attempt"
 * needs a previous attempt to be new against.
 */
export function improvementsView(r: ReportT): ImprovementView[] {
	const hasPrevious = typeof r.deltas?.overall?.vs_previous === 'number';
	return r.analysis.improvements.slice(0, 3).map((m: Improvement, i) => {
		const status = m.status && (m.status !== 'new' || hasPrevious) ? m.status : null;
		const steps = (m.steps ?? []).map((s) => s.trim()).filter(Boolean);
		return {
			n: i + 1,
			title: m.text,
			seen: seenIn(m.question_ids ?? [], r.questions),
			status,
			statusLabel: status ? STATUS_LABEL[status] : '',
			why: (m.why ?? '').trim(),
			quote: (m.quote ?? '').trim(),
			steps: steps.length ? steps : m.how_to_fix?.trim() ? [m.how_to_fix.trim()] : [],
			better: (m.stronger_version ?? '').trim()
		};
	});
}

/** "1 min 12 s", "34 s". */
export function fmtDuration(seconds: number | null | undefined): string {
	if (typeof seconds !== 'number' || Number.isNaN(seconds)) return '–';
	const s = Math.round(seconds);
	if (s < 60) return `${s} s`;
	const m = Math.floor(s / 60);
	const rest = s % 60;
	return rest ? `${m} min ${rest} s` : `${m} min`;
}

export interface DeliveryItem {
	label: string;
	value: string;
	note: string;
	tone: 'good' | 'watch' | 'none';
}

const range = (lo?: number | null, hi?: number | null, unit = '') =>
	lo != null && hi != null ? `${lo}–${hi}${unit}` : hi != null ? `under ${hi}${unit}` : '';

/**
 * "How you sounded": five measures, each a value and a judgement in words. From the backend's
 * delivery_summary (AMI-43); without it, the plain averages and no judgement.
 */
export function deliveryView(r: ReportT): DeliveryItem[] {
	const d: DeliveryBands | null | undefined = r.delivery_summary;
	if (!d) {
		const avg = deliverySummary(r.questions);
		if (!avg) return [];
		return [
			{
				label: 'Speaking pace',
				value: `${fmt1(avg.words_per_minute)} wpm`,
				note: '',
				tone: 'none'
			},
			{
				label: 'Filler words',
				value: fmt1(avg.fillers_per_100_words),
				note: 'per 100 words',
				tone: 'none'
			},
			{ label: 'Average answer', value: fmtDuration(avg.answer_seconds), note: '', tone: 'none' },
			{
				label: 'Time to first word',
				value: avg.time_to_first_word_s === null ? '–' : `${fmt1(avg.time_to_first_word_s)} s`,
				note: '',
				tone: 'none'
			},
			{ label: 'Follow-ups needed', value: String(avg.followups_needed), note: '', tone: 'none' }
		];
	}
	const tone = (b: string | null): DeliveryItem['tone'] =>
		b === 'good' || b === 'watch' ? b : 'none';
	const wpm = d.words_per_minute;
	const fill = d.fillers_per_100_words;
	const ans = d.average_answer_seconds;
	const first = d.time_to_first_word_s;
	const fu = d.followups_needed;
	const paceNote =
		wpm.band === 'good'
			? `Comfortable (${range(wpm.good_min, wpm.good_max)})`
			: wpm.band === 'watch' &&
				  wpm.value !== null &&
				  wpm.good_min != null &&
				  wpm.value < wpm.good_min
				? `A little slow, aim for ${range(wpm.good_min, wpm.good_max)}`
				: wpm.band === 'watch'
					? `A little fast, aim for ${range(wpm.good_min, wpm.good_max)}`
					: '';
	const ansNote =
		ans.band === 'good'
			? `Good length (${range(ans.good_min, ans.good_max, ' s')})`
			: ans.band === 'watch' &&
				  ans.value !== null &&
				  ans.good_min != null &&
				  ans.value < ans.good_min
				? `Short, aim for ${range(ans.good_min, ans.good_max, ' s')}`
				: ans.band === 'watch'
					? `Long, aim for ${range(ans.good_min, ans.good_max, ' s')}`
					: '';
	return [
		{
			label: 'Speaking pace',
			value: wpm.value === null ? '–' : `${Math.round(wpm.value)} wpm`,
			note: paceNote,
			tone: tone(wpm.band)
		},
		{
			label: 'Filler words',
			value: fill.value === null ? '–' : fmt1(fill.value),
			note:
				fill.value === null
					? ''
					: fill.band === 'watch'
						? `per 100 words, aim ${range(null, fill.good_max)}`
						: 'per 100 words',
			tone: tone(fill.band)
		},
		{
			label: 'Average answer',
			value: fmtDuration(ans.value),
			note: ansNote,
			tone: tone(ans.band)
		},
		{
			label: 'Time to first word',
			value: first.value === null ? '–' : `${fmt1(first.value)} s`,
			note: first.band === 'good' ? 'Natural' : first.band === 'watch' ? 'Slow to start' : '',
			tone: tone(first.band)
		},
		{
			label: 'Follow-ups needed',
			value: fu.value === null ? '–' : fu.of != null ? `${fu.value} of ${fu.of}` : String(fu.value),
			note:
				fu.band === 'watch'
					? 'Answers often missed a key part'
					: fu.band === 'good'
						? 'Most answers were complete'
						: '',
			tone: tone(fu.band)
		}
	];
}

/** "Teamwork · targets area 2" for a Practise next row. */
export function practiseWhy(tags: string[], targets: number | null | undefined): string {
	const label = tags[0] ? tagLabel(tags[0]) : '';
	// friendly labels (AMI-64) as they are; a plain tag gets a capital
	const topic = label && label === tags[0] ? label.charAt(0).toUpperCase() + label.slice(1) : label;
	const area = typeof targets === 'number' ? `targets area ${targets + 1}` : '';
	return [topic, area].filter(Boolean).join(' · ');
}
