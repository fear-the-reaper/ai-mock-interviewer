// Sessions (one attempt at an interview, docs/wave10-product.md §2): `GET /api/sessions/{id}`
// returns the raw row with `interview_snapshot` (title, interviewer_persona, questions).
import { api as defaultApi } from './api';
import type { InterviewRow as SessionView, InterviewStatus, Rubric } from './types';

export interface SessionMeta {
	title: string;
	persona: string;
	questionCount: number;
	interviewId: number | null;
}

export const DEFAULT_META: SessionMeta = {
	title: 'Mock interview',
	persona: '',
	questionCount: 0,
	interviewId: null
};

type Getter = { get: <T>(path: string) => Promise<T> };
type Snapshot = {
	title?: unknown;
	interviewer_persona?: unknown;
	persona?: unknown;
	questions?: unknown;
};
type Row = { interview_snapshot?: Snapshot; bank_snapshot?: Snapshot; interview_id?: unknown };

function metaOf(row: Row): SessionMeta {
	const snap = row.interview_snapshot ?? row.bank_snapshot ?? {};
	const persona = snap.interviewer_persona ?? snap.persona;
	const questions = Array.isArray(snap.questions) ? snap.questions : [];
	return {
		title: typeof snap.title === 'string' && snap.title.trim() ? snap.title : DEFAULT_META.title,
		persona: typeof persona === 'string' ? persona : '',
		questionCount: questions.length,
		interviewId: typeof row.interview_id === 'number' ? row.interview_id : null
	};
}

/** Never throws: the room works without a title (dev socket, signed-out, network trouble). */
export async function loadSessionMeta(id: string, api: Getter = defaultApi): Promise<SessionMeta> {
	try {
		return metaOf(await api.get<Row>(`/sessions/${encodeURIComponent(id)}`));
	} catch {
		return DEFAULT_META;
	}
}

// ---- session pages (report) ----

type RawSession = {
	id: string;
	status: InterviewStatus;
	started_at: string;
	ended_at: string | null;
	interview_id?: number | null;
	interview_snapshot?: {
		title?: string;
		interviewer_persona?: string;
		questions?: unknown[];
		tags?: unknown;
	};
	bank_snapshot?: SessionView['bank_snapshot'];
	rubric_snapshot: Rubric;
};

export type SessionPage = SessionView & {
	interview_id: number | null;
	persona: string;
	/** The interview's tags as they were at the start (AMI-64: its interview type). */
	tags: string[];
};

/** Normalises a v3 session row (or a pre-v3 interview row) into what the report views read. */
export function toSessionView(raw: RawSession): SessionPage {
	const snap = raw.interview_snapshot;
	const title = snap?.title ?? raw.bank_snapshot?.title ?? 'Mock interview';
	return {
		id: raw.id,
		status: raw.status,
		started_at: raw.started_at,
		ended_at: raw.ended_at,
		rubric_snapshot: raw.rubric_snapshot,
		bank_snapshot: raw.bank_snapshot ?? { title, closing: '', questions: [] },
		interview_id: raw.interview_id ?? null,
		persona: snap?.interviewer_persona ?? '',
		tags: Array.isArray(snap?.tags)
			? (snap.tags as unknown[]).filter((t): t is string => typeof t === 'string')
			: []
	};
}

/** Loads the session row for the report pages. Throws ApiError. */
export async function loadSession(id: string, api: Getter = defaultApi): Promise<SessionPage> {
	return toSessionView(await api.get<RawSession>(`/sessions/${encodeURIComponent(id)}`));
}
