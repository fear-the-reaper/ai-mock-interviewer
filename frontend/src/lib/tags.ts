// Tag labels and interview types (AMI-64), in one place. Tags stay lowercase in the data and in
// filters; only what a person reads changes. Pinned: IMPLEMENTATION_PLAN.md › Shared Contracts ›
// "Interview types and GET /api/ask-questions".

/** The four interview-type tags, in display order. */
export const INTERVIEW_TYPES = [
	'pd-interview',
	'resident-interview',
	'faculty-interview',
	'chair-interview'
] as const;
export type InterviewType = (typeof INTERVIEW_TYPES)[number];

/** The starter interviews that make up a whole IMG interview day, and their page (AMI-66). */
export const TEMPLATE_TAG = 'img-residency-template';
export const TEMPLATE_PATH = '/templates/img-residency';
export const TEMPLATE_INTRO =
	'Practise each interview of a residency interview day. Do them in order, or start with the one you need most.';
export const TEMPLATE_TITLE = 'IMG Residency Template';
export const TEMPLATE_LEDE =
	'A full IMG interview day: program director, residents, faculty and chair';

const LABELS: Record<string, string> = {
	'pd-interview': 'PD interview',
	'resident-interview': 'Resident interview',
	'faculty-interview': 'Faculty interview',
	'chair-interview': 'Chair interview',
	[TEMPLATE_TAG]: TEMPLATE_TITLE
};

/** What a tag pill says: a friendly label for the interview tags, the tag itself otherwise. */
export const tagLabel = (tag: string): string => LABELS[tag] ?? tag;

/** "Questions you could ask the …" */
export const ASK_WHO: Record<InterviewType, string> = {
	'pd-interview': 'program director',
	'resident-interview': 'residents',
	'faculty-interview': 'faculty',
	'chair-interview': 'chair'
};

const isType = (t: string): t is InterviewType =>
	(INTERVIEW_TYPES as readonly string[]).includes(t);

/** The interview's type: the first type tag in display order, or null (General, most own ones). */
export function interviewType(tags: readonly string[] | null | undefined): InterviewType | null {
	const found = (tags ?? []).filter(isType);
	return INTERVIEW_TYPES.find((t) => found.includes(t)) ?? null;
}

/** One of the template's four starter interviews. A user's own copy keeps the tag but isn't
 *  part of the template (AMI-66). */
export const inTemplate = (r: { tags: string[]; shared?: boolean }): boolean =>
	r.tags.includes(TEMPLATE_TAG) && r.shared !== false;

/**
 * Splits interviews into the template group, in type order (PD, resident, faculty, chair, not
 * list position), and the rest. Each interview appears in exactly one of the two.
 */
export function splitTemplate<T extends { tags: string[]; shared?: boolean }>(
	rows: T[]
): { template: T[]; rest: T[] } {
	const template: T[] = [];
	const rest: T[] = [];
	for (const r of rows) (inTemplate(r) ? template : rest).push(r);
	const rank = (r: T) => {
		const t = interviewType(r.tags);
		return t ? INTERVIEW_TYPES.indexOf(t) : INTERVIEW_TYPES.length;
	};
	template.sort((a, b) => rank(a) - rank(b));
	return { template, rest };
}
