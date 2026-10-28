// Step-2 rubric edits are sent as a per-criterion diff (DECISIONS.md), matching
// backend/app/rubric_edits.py: ids and the set of criteria never change.
import type { Rubric } from './types';

export interface CriterionEdit {
	id: string;
	name?: string;
	description?: string;
	weight?: number;
}

export function diffRubric(original: Rubric, edited: Rubric): CriterionEdit[] {
	const out: CriterionEdit[] = [];
	for (const c of edited.criteria) {
		const o = original.criteria.find((x) => x.id === c.id);
		if (!o) continue;
		const e: CriterionEdit = { id: c.id };
		if (c.name !== o.name) e.name = c.name;
		if (c.description !== o.description) e.description = c.description;
		if (c.weight !== o.weight) e.weight = c.weight;
		if (Object.keys(e).length > 1) out.push(e);
	}
	return out;
}

/** Problems that block starting an interview with the edited rubric. */
export function editProblems(edited: Rubric): string[] {
	const errs: string[] = [];
	for (const c of edited.criteria) {
		if (!Number.isFinite(c.weight) || !(c.weight > 0)) errs.push(`${c.id}: weight must be above 0`);
		if (!c.name.trim()) errs.push(`${c.id}: name is required`);
		if (!c.description.trim()) errs.push(`${c.id}: description is required`);
	}
	return errs;
}
