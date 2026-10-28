// Pure builder rules (docs/wave10-product.md §2 table constraints), shared by the forms.
import type { InterviewInput, QuestionInput } from './library';
import type { Criterion, Rubric } from './types';

export const LIMITS = {
	question: 500,
	keyPoint: 200,
	keyPoints: 8,
	tag: 30,
	tags: 10,
	title: 120,
	persona: 600,
	minQuestions: 1,
	maxQuestions: 15
} as const;

/** Tags are lowercase categories: trimmed, inner whitespace collapsed. */
export const normalizeTag = (t: string) => t.trim().toLowerCase().replace(/\s+/g, ' ');

// Mirrors backend/app/interview_model.py `_TAG = ^[\w][\w +#&/.-]*$` (Python's \w is Unicode
// letters, digits and underscore).
const TAG_PATTERN = /^[\p{L}\p{N}_][\p{L}\p{N}_ +#&/.-]*$/u;

/** Why a typed tag can't be added, or null. */
export function tagProblem(raw: string, tags: string[] = []): string | null {
	const t = normalizeTag(raw);
	if (!t) return null;
	if (t.length > LIMITS.tag) return `Keep tags under ${LIMITS.tag} characters.`;
	if (!TAG_PATTERN.test(t)) return 'Use letters, digits, spaces and - _ . / & + #.';
	if (tags.length >= LIMITS.tags && !tags.includes(t)) return `At most ${LIMITS.tags} tags.`;
	return null;
}

export function addTag(tags: string[], raw: string): string[] {
	const t = normalizeTag(raw);
	if (!t || tags.includes(t) || tagProblem(t, tags)) return tags;
	return [...tags, t];
}

/** Autocomplete: known tags starting with (then containing) the typed text, not already chosen. */
export function suggestTags(known: string[], typed: string, chosen: string[], max = 6): string[] {
	const q = normalizeTag(typed);
	const pool = known.filter((t) => !chosen.includes(t));
	if (!q) return pool.slice(0, max);
	const starts = pool.filter((t) => t.startsWith(q));
	const contains = pool.filter((t) => !t.startsWith(q) && t.includes(q));
	return [...starts, ...contains].slice(0, max);
}

export type Problems<K extends string> = Partial<Record<K, string>>;

export function validateQuestion(q: QuestionInput): Problems<'question' | 'key_points' | 'tags'> {
	const e: Problems<'question' | 'key_points' | 'tags'> = {};
	const text = q.question.trim();
	if (!text) e.question = 'Write the question.';
	else if (text.length > LIMITS.question)
		e.question = `Keep it under ${LIMITS.question} characters.`;
	const points = q.key_points.map((p) => p.trim()).filter(Boolean);
	if (points.length > LIMITS.keyPoints) e.key_points = `At most ${LIMITS.keyPoints} key points.`;
	else if (points.some((p) => p.length > LIMITS.keyPoint))
		e.key_points = `Keep each key point under ${LIMITS.keyPoint} characters.`;
	if (q.tags.length > LIMITS.tags) e.tags = `At most ${LIMITS.tags} tags.`;
	return e;
}

export function cleanQuestion(q: QuestionInput): QuestionInput {
	return {
		question: q.question.trim(),
		key_points: q.key_points.map((p) => p.trim()).filter(Boolean),
		tags: [...new Set(q.tags.map(normalizeTag).filter(Boolean))]
	};
}

export function validateInterview(
	i: InterviewInput
): Problems<'title' | 'interviewer_persona' | 'question_ids' | 'rubric_id' | 'tags'> {
	const e: Problems<'title' | 'interviewer_persona' | 'question_ids' | 'rubric_id' | 'tags'> = {};
	const title = i.title.trim();
	if (!title) e.title = 'Give the interview a title.';
	else if (title.length > LIMITS.title)
		e.title = `Keep the title under ${LIMITS.title} characters.`;
	if (i.interviewer_persona.length > LIMITS.persona)
		e.interviewer_persona = `Keep the persona under ${LIMITS.persona} characters.`;
	if (i.question_ids.length < LIMITS.minQuestions) e.question_ids = 'Add at least one question.';
	else if (i.question_ids.length > LIMITS.maxQuestions)
		e.question_ids = `At most ${LIMITS.maxQuestions} questions per interview.`;
	else if (new Set(i.question_ids).size !== i.question_ids.length)
		e.question_ids = 'A question can only appear once.';
	if (!i.rubric_id) e.rubric_id = 'Choose a rubric.';
	if (i.tags.length > LIMITS.tags) e.tags = `At most ${LIMITS.tags} tags.`;
	return e;
}

/** Moves item `from` to `to` (reordering the interview's questions). */
export function move<T>(list: T[], from: number, to: number): T[] {
	if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list;
	const next = [...list];
	const [item] = next.splice(from, 1);
	next.splice(to, 0, item);
	return next;
}

/** Example personas the author can insert (owner: name, role, company, tone). */
export const EXAMPLE_PERSONAS: { label: string; text: string }[] = [
	{
		label: 'Warm hiring manager',
		text: 'Maya, a warm but direct hiring manager at a mid-size software company. Speaks plainly, keeps answers moving, never lectures.'
	},
	{
		label: 'Startup recruiter',
		text: 'Sam, a friendly recruiter at a fast-growing startup. Upbeat and conversational; looks for clear stories with concrete outcomes.'
	},
	{
		label: 'System design lead',
		text: 'Priya, a staff engineer who runs system design interviews at a large tech company. Precise and technical; probes trade-offs and failure modes.'
	},
	{
		label: 'Calm panel chair',
		text: 'Dr. Ana Ruiz, a calm senior research lead chairing a panel at a university lab. Patient, formal, gives the candidate time to think.'
	}
];

// ---- rubric form ----

/** A criterion id from its name: lowercase words joined by hyphens, unique within the rubric. */
export function criterionId(name: string, taken: string[]): string {
	const base =
		name
			.toLowerCase()
			.normalize('NFKD')
			.replace(/[^a-z0-9]+/g, '-')
			.replace(/^-+|-+$/g, '')
			.slice(0, 40) || 'criterion';
	let id = base;
	for (let n = 2; taken.includes(id); n++) id = `${base}-${n}`;
	return id;
}

export const blankCriterion = (): Criterion => ({ id: '', name: '', weight: 1, description: '' });

/** Fills missing ids from names before saving; keeps existing ids stable. */
export function withIds(r: Rubric): Rubric {
	const taken: string[] = [];
	const criteria = r.criteria.map((c) => {
		const id = c.id && !taken.includes(c.id) ? c.id : criterionId(c.name, taken);
		taken.push(id);
		return { ...c, id, name: c.name.trim(), description: c.description.trim() };
	});
	return { title: r.title.trim(), criteria };
}
