// Shapes mirrored from backend/app/models.py and backend/app/routes/api.py.

export interface Question {
	id: string;
	text: string;
	key_points: string[];
}
/** Optional intro stage (docs/interview-stages.md §3); banks without it start at question 1. */
export interface IntroBlock {
	opening: string;
	question: string;
	max_followups?: number;
}
export interface Bank {
	title: string;
	/** Required when there is no `intro` block; banks with one use `intro.opening` instead. */
	greeting?: string;
	closing: string;
	questions: Question[];
	intro?: IntroBlock | null;
}
export interface Criterion {
	id: string;
	name: string;
	weight: number;
	description: string;
}
export interface Rubric {
	title: string;
	criteria: Criterion[];
}

/** A stored rubric row (`GET /api/rubrics`): `{id, data, created_at, shared}`. */
export interface JsonRow<T> {
	id: string;
	data: T;
	created_at: string;
	/** Starter content shared with every user (owner_id null); read-only for everyone. */
	shared?: boolean;
}

/** One row of `GET /api/interviews` (newest first, keyset-paginated on `started_at`). */
export interface InterviewListRow {
	id: string;
	status: InterviewStatus;
	/** The bank title from the interview's snapshot. */
	title: string | null;
	started_at: string;
	ended_at: string | null;
	/** Null unless a report exists. */
	overall_score?: number | null;
}

export type InterviewStatus =
	'IN_PROGRESS' | 'ANALYZING' | 'COMPLETE' | 'CANCELLED' | 'ABORTED' | 'FAILED';

export interface InterviewRow {
	id: string;
	status: InterviewStatus;
	bank_snapshot: Bank;
	rubric_snapshot: Rubric;
	started_at: string;
	ended_at: string | null;
}

export interface CriterionScore {
	id: string;
	score: number;
	evidence: string[];
	reason: string;
}
export interface GradeOutput {
	transcript: string;
	criteria: CriterionScore[];
	covered_points: string[];
	missed_points: string[];
	should_have_said: string[];
	avoid_saying: string[];
}
export interface DeliveryMetrics {
	answer_seconds: number;
	words: number;
	words_per_minute: number;
	time_to_first_word_s: number | null;
	fillers_per_100_words: number;
	followups_needed: number;
}
export type QuestionStatus = 'graded' | 'no_answer' | 'ungraded';
export interface QuestionResult {
	position: number;
	question_id: string;
	asked_text: string;
	followups: string[];
	result: GradeOutput | null;
	score: number | null;
	metrics: DeliveryMetrics | null;
	status: QuestionStatus;
	prompt_version: string | null;
}
export type ImprovementStatus = 'new' | 'repeated' | 'improving';
export interface Improvement {
	/** The title. */
	text: string;
	how_to_fix: string;
	question_ids: string[];
	/** analyze-v4 (AMI-43); empty on v3 reports. */
	why?: string;
	/** A verbatim phrase from the candidate, or "" when it wasn't found in a transcript. */
	quote?: string;
	steps?: string[];
	stronger_version?: string;
	status?: ImprovementStatus;
}
export interface Analysis {
	summary: string;
	/** analyze-v3: neutral account of what was discussed (may also arrive at the report's top level). */
	interview_summary?: string | null;
	progress?: ProgressText | null;
	/** What the interviewer said aloud at the end (stages v2); absent on older reports. */
	spoken_feedback?: string | null;
	strengths: string[];
	improvements: Improvement[];
	say_more: string[];
	avoid_saying: string[];
	/** analyze-v4: how the candidate did on each criterion, keyed by criterion id; {} on v3. */
	criterion_notes?: Record<string, string>;
	/** analyze-v4: the one-line verdict per question, keyed by question id; {} on v3. */
	question_notes?: Record<string, string>;
}
/** analyze-v3 `progress` (docs/wave10-product.md §5): text only, no numbers. */
export interface ProgressText {
	summary: string;
	improved: string[];
	unchanged: string[];
	addressed_previous_improvements: {
		text: string;
		addressed: 'yes' | 'partly' | 'no';
		evidence: string;
	}[];
}
export interface Delta {
	vs_previous: number | null;
	vs_first: number | null;
}
/** Backend-computed differences vs the previous and the first attempt. */
export interface Deltas {
	overall: Delta;
	criteria: Record<string, Delta>;
}

export type Band = 'good' | 'watch' | null;
export interface DeliveryValue {
	value: number | null;
	band: Band;
	good_min?: number | null;
	good_max?: number | null;
}
/** Computed by the backend at read time from the questions' metrics (AMI-43). */
export interface DeliveryBands {
	words_per_minute: DeliveryValue;
	fillers_per_100_words: DeliveryValue;
	average_answer_seconds: DeliveryValue;
	time_to_first_word_s: DeliveryValue;
	followups_needed: { value: number | null; of: number | null; band: Band };
}
export interface PractiseNext {
	question_id: number;
	text: string;
	tags: string[];
	/** 0-based index into analysis.improvements, or null. */
	targets: number | null;
}

/** One completed session in the report's tracking timeline (AMI-45), oldest first. */
export interface TrackingSession {
	session_id: string;
	ended_at: string | null;
	interview_id: number | null;
	title: string;
	overall_score: number | null;
	/** This report's session (always the last entry). */
	current: boolean;
}
export type ThreadStatus = 'resolved' | 'improving' | 'open';
/** An area to improve followed across sessions (AMI-44/45). */
export interface TrackingThread {
	id: string;
	area: string;
	status: ThreadStatus;
	/** One line, built by the backend. */
	detail: string;
	evidence: string | null;
	seen: number;
	of: number;
	interviews: number;
	/** The sessions it came up in, oldest first: a filled dot for each. */
	session_ids: string[];
	/** Index into this report's analysis.improvements when it was raised here. */
	improvement_index: number | null;
	first_seen: string;
	last_seen: string;
}
/** Progress across every session up to this one, computed at read time (AMI-45). */
export interface Tracking {
	sessions_compared: number;
	interviews_compared: number;
	timeline: TrackingSession[];
	improved: TrackingThread[];
	not_improved: TrackingThread[];
	new: TrackingThread[];
}

export interface Report {
	/** The session id (kept under its pre-v3 name); `session_id` carries the same value. */
	interview_id: string;
	session_id?: string;
	interview_summary?: string | null;
	progress?: ProgressText | null;
	deltas?: Deltas | null;
	overall_score: number | null;
	criteria: Record<string, number>;
	questions: QuestionResult[];
	analysis: Analysis;
	prompt_version: string;
	delivery_summary?: DeliveryBands | null;
	practise_next?: PractiseNext[] | null;
	/** Absent on older backends: the report then hides "Progress across your sessions". */
	tracking?: Tracking | null;
}
