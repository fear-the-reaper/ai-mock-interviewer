// Client-side mirrors of the backend validation rules (backend/app/models.py): unique ids,
// at least one question / criterion, weights above 0, the optional intro block and its template
// placeholders. The backend re-validates on upload.
import type { Bank, Rubric } from './types';

const isStr = (v: unknown): v is string => typeof v === 'string' && v.trim().length > 0;
const isObj = (v: unknown): v is Record<string, unknown> =>
	typeof v === 'object' && v !== null && !Array.isArray(v);

function duplicateIds(items: { id?: unknown }[]): string[] {
	const seen = new Set<string>();
	const dups = new Set<string>();
	for (const it of items) {
		if (typeof it.id !== 'string') continue;
		if (seen.has(it.id)) dups.add(it.id);
		seen.add(it.id);
	}
	return [...dups];
}

// Same pattern and allow-list as backend/app/models.py `_PLACEHOLDER` / `_ALLOWED_PLACEHOLDERS`.
const PLACEHOLDER = /\{([a-z_]+)\}/g;
const ALLOWED_PLACEHOLDERS = new Set(['name_clause', 'question_count']);

/** Unknown `{placeholder}` names in a template, sorted, as the backend reports them. */
export function unknownPlaceholders(text: string): string[] {
	const found = new Set<string>();
	for (const m of text.matchAll(PLACEHOLDER)) if (!ALLOWED_PLACEHOLDERS.has(m[1])) found.add(m[1]);
	return [...found].sort();
}

function checkTemplate(text: unknown, where: string, errs: string[]) {
	if (typeof text !== 'string') return;
	const bad = unknownPlaceholders(text);
	if (bad.length)
		errs.push(`${where}: unknown placeholder(s) ${bad.map((b) => `{${b}}`).join(', ')}`);
}

function validateIntro(intro: unknown, errs: string[]) {
	if (!isObj(intro)) {
		errs.push('intro must be an object');
		return;
	}
	if (!isStr(intro.opening)) errs.push('intro.opening is required');
	if (!isStr(intro.question)) errs.push('intro.question is required');
	const mf = intro.max_followups;
	if (mf !== undefined && !(Number.isInteger(mf) && (mf as number) >= 0 && (mf as number) <= 2))
		errs.push('intro.max_followups must be 0, 1 or 2');
	checkTemplate(intro.opening, 'intro.opening', errs);
	checkTemplate(intro.question, 'intro.question', errs);
}

/** Returns a list of problems; empty means the value is a valid bank. */
export function validateBank(v: unknown): string[] {
	const errs: string[] = [];
	if (!isObj(v)) return ['bank must be a JSON object'];
	for (const k of ['title', 'closing'] as const) {
		if (!isStr(v[k])) errs.push(`${k} is required`);
	}
	const hasIntro = v.intro !== undefined && v.intro !== null;
	if (hasIntro) validateIntro(v.intro, errs);
	else if (!isStr(v.greeting)) errs.push('a bank without an intro block needs a greeting');
	if (v.greeting !== undefined && typeof v.greeting !== 'string')
		errs.push('greeting must be text');
	checkTemplate(v.greeting, 'greeting', errs);
	checkTemplate(v.closing, 'closing', errs);
	const qs = v.questions;
	if (!Array.isArray(qs) || qs.length === 0) {
		errs.push('at least one question is required');
		return errs;
	}
	qs.forEach((q, i) => {
		if (!isObj(q)) return errs.push(`question ${i + 1}: must be an object`);
		if (!isStr(q.id)) errs.push(`question ${i + 1}: id is required`);
		if (!isStr(q.text)) errs.push(`question ${i + 1}: text is required`);
		if (q.key_points !== undefined && !Array.isArray(q.key_points))
			errs.push(`question ${i + 1}: key_points must be a list`);
	});
	for (const d of duplicateIds(qs as { id?: unknown }[])) errs.push(`duplicate question id "${d}"`);
	return errs;
}

/** Returns a list of problems; empty means the value is a valid rubric. */
export function validateRubric(v: unknown): string[] {
	const errs: string[] = [];
	if (!isObj(v)) return ['rubric must be a JSON object'];
	if (!isStr(v.title)) errs.push('title is required');
	const cs = v.criteria;
	if (!Array.isArray(cs) || cs.length === 0) {
		errs.push('at least one criterion is required');
		return errs;
	}
	cs.forEach((c, i) => {
		if (!isObj(c)) return errs.push(`criterion ${i + 1}: must be an object`);
		if (!isStr(c.id)) errs.push(`criterion ${i + 1}: id is required`);
		if (!isStr(c.name)) errs.push(`criterion ${i + 1}: name is required`);
		if (!isStr(c.description)) errs.push(`criterion ${i + 1}: description is required`);
		if (typeof c.weight !== 'number' || !(c.weight > 0))
			errs.push(`criterion ${i + 1}: weight must be above 0`);
	});
	for (const d of duplicateIds(cs as { id?: unknown }[]))
		errs.push(`duplicate criterion id "${d}"`);
	return errs;
}

export function parseJsonFile(text: string): { value: unknown; error?: string } {
	try {
		return { value: JSON.parse(text) };
	} catch (e) {
		return { value: null, error: `invalid JSON: ${(e as Error).message}` };
	}
}

/** Relative weights → shares that sum to 1 (2, 1, 1 → 0.5, 0.25, 0.25). */
export function normalisedWeights(rubric: Rubric): Record<string, number> {
	const total = rubric.criteria.reduce((s, c) => s + (c.weight > 0 ? c.weight : 0), 0);
	const out: Record<string, number> = {};
	for (const c of rubric.criteria) out[c.id] = total > 0 && c.weight > 0 ? c.weight / total : 0;
	return out;
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

/** "Intro + 4 questions" for staged banks, "5 questions" otherwise. */
export const bankSummary = (b: Bank) =>
	b.intro
		? `Intro + ${plural(b.questions.length, 'question')}`
		: plural(b.questions.length, 'question');

/** One line for /interviews/new describing how the chosen bank runs. */
export const bankFlow = (b: Bank) =>
	b.intro
		? `Starts with a short introduction about you, then ${plural(b.questions.length, 'question')}.`
		: `${plural(b.questions.length, 'question')}, no introduction.`;
export const rubricSummary = (r: Rubric) => `${r.criteria.length} criteria`;
