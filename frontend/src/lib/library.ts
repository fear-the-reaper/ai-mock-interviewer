// The builder's data (docs/wave10-product.md §2): questions, interview templates and sessions,
// against the pinned API. Shapes here are the contract; deviations go through the Manager.
import { api as defaultApi, ApiError } from './api';
import type { InterviewStatus, JsonRow, Rubric } from './types';

export interface QuestionRow {
	id: number;
	question: string;
	key_points: string[];
	tags: string[];
	shared: boolean;
	created_at?: string;
	/** How many of the caller's interviews contain it (AMI-43); absent on older backends. */
	used_in?: number;
}
export type QuestionInput = Pick<QuestionRow, 'question' | 'key_points' | 'tags'>;

/** A question the candidate can ask the interviewer (AMI-64, read-only starter content). */
export interface AskQuestion {
	id: number;
	text: string;
	who: string[];
}

export interface InterviewRow {
	id: number;
	title: string;
	interviewer_persona: string;
	question_ids: number[];
	rubric_id: string;
	tags: string[];
	shared: boolean;
	question_count?: number;
	rubric_title?: string | null;
	/** The caller's number of sessions of this interview. */
	attempts?: number;
	/** The caller's best overall score on it (AMI-43); absent or null before any report. */
	best_score?: number | null;
	created_at?: string;
}
export interface InterviewDetail extends InterviewRow {
	questions: QuestionRow[];
}
export type InterviewInput = Pick<
	InterviewRow,
	'title' | 'interviewer_persona' | 'question_ids' | 'rubric_id' | 'tags'
>;

/** One completed attempt, oldest first (`GET /interviews/{id}/progress`). */
export interface ProgressPoint {
	session_id: string;
	ended_at: string | null;
	overall_score: number | null;
	criteria: Record<string, number> | null;
}

export interface SessionRow {
	id: string;
	interview_id: number | null;
	title: string | null;
	status: InterviewStatus;
	started_at: string;
	ended_at: string | null;
	overall_score: number | null;
}

type Api = typeof defaultApi;

export const enc = encodeURIComponent;

/** The whole question library in one request (AMI-63): 245 starters plus the user's own; the
 *  API allows up to 1000 here. The Questions page and the builder's picker both use it. */
export const QUESTIONS_LIMIT = 1000;

export function makeLibrary(api: Api = defaultApi) {
	return {
		listQuestions: () => api.get<QuestionRow[]>(`/questions?limit=${QUESTIONS_LIMIT}`),
		createQuestion: (q: QuestionInput) => api.post<QuestionRow>('/questions', q),
		updateQuestion: (id: number, q: Partial<QuestionInput>) =>
			api.patch<QuestionRow>(`/questions/${id}`, q),
		deleteQuestion: (id: number) => api.del(`/questions/${id}`),
		importQuestions: (payload: unknown) => api.post<QuestionRow[]>('/questions/import', payload),
		listAskQuestions: (who: string) =>
			api.get<AskQuestion[]>(`/ask-questions?who=${encodeURIComponent(who)}`),

		listInterviews: (tag?: string) =>
			api.get<InterviewRow[]>(tag ? `/interviews?tag=${enc(tag)}` : '/interviews'),
		getInterview: (id: number | string) =>
			api.get<InterviewDetail>(`/interviews/${enc(String(id))}`),
		createInterview: (i: InterviewInput) => api.post<InterviewRow>('/interviews', i),
		updateInterview: (id: number, i: Partial<InterviewInput>) =>
			api.patch<InterviewRow>(`/interviews/${id}`, i),
		deleteInterview: (id: number) => api.del(`/interviews/${id}`),

		listRubrics: () => api.get<JsonRow<Rubric>[]>('/rubrics'),
		createRubric: (r: Rubric) => api.post<JsonRow<Rubric>>('/rubrics', r),
		updateRubric: (id: string, r: Rubric) => api.patch<JsonRow<Rubric>>(`/rubrics/${enc(id)}`, r),
		deleteRubric: (id: string) => api.del(`/rubrics/${enc(id)}`),

		getProgress: (interviewId: number) =>
			api.get<ProgressPoint[]>(`/interviews/${interviewId}/progress`),
		startSession: (interview_id: number) => api.post<{ id: string }>('/sessions', { interview_id }),
		listSessions: (opts: { interviewId?: number; limit?: number; before?: string | null } = {}) => {
			const q = new URLSearchParams({ limit: String(opts.limit ?? 20) });
			if (opts.interviewId !== undefined) q.set('interview_id', String(opts.interviewId));
			if (opts.before) q.set('before', opts.before);
			return api.get<SessionRow[]>(`/sessions?${q}`);
		}
	};
}

export const library = makeLibrary();

/** 409 `{detail, interviews: [ids]}`: the interviews still using it, else null. */
function inUse(e: unknown, detail: string): number[] | null {
	if (!(e instanceof ApiError) || e.status !== 409 || e.detail !== detail) return null;
	const ids = (e.body as { interviews?: unknown })?.interviews;
	return Array.isArray(ids) ? ids.filter((x): x is number => typeof x === 'number') : [];
}
export const questionInUse = (e: unknown) => inUse(e, 'question_in_use');
export const rubricInUse = (e: unknown) => inUse(e, 'rubric_in_use');

/** 422 on POST /sessions: which account step is missing, else null. */
export function sessionBlocker(e: unknown): 'name_required' | 'profile_required' | null {
	if (!(e instanceof ApiError) || e.status !== 422) return null;
	return e.detail === 'name_required' || e.detail === 'profile_required' ? e.detail : null;
}
