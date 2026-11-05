// The pill filter row on Interviews and Questions (docs/design/redesign.md): All · Yours ·
// Starter · then every tag by count. One pill is selected at a time; a tag pill on a row selects
// the same filter, and clicking it again returns to All. `?tag=` opens a page already filtered.
// Pills read the friendly label for the interview tags (tags.ts); filters keep the raw tag.

import { tagLabel } from './tags';

export interface Filterable {
	tags: string[];
	shared: boolean;
}

/** 'all' | 'yours' | 'starter' | 'tag:<name>' (prefixed, so a tag called "starter" stays a tag). */
export type FilterId = string;

export interface FilterOption {
	id: FilterId;
	label: string;
	count: number;
}

export const ALL: FilterId = 'all';
export const tagFilter = (tag: string): FilterId => `tag:${tag}`;
export const filterTag = (id: FilterId): string | null =>
	id.startsWith('tag:') ? id.slice(4) : null;

/** Every tag in use, most used first, then alphabetical. */
export function tagCounts(rows: { tags: string[] }[]): { tag: string; count: number }[] {
	const counts = new Map<string, number>();
	for (const r of rows) for (const t of r.tags) counts.set(t, (counts.get(t) ?? 0) + 1);
	return [...counts]
		.map(([tag, count]) => ({ tag, count }))
		.sort((a, b) => b.count - a.count || a.tag.localeCompare(b.tag));
}

/** The pills: All, Yours (Interviews only), Starter, then the tags. */
export function filterOptions(rows: Filterable[], opts: { yours?: boolean } = {}): FilterOption[] {
	const out: FilterOption[] = [{ id: ALL, label: 'All', count: rows.length }];
	if (opts.yours)
		out.push({ id: 'yours', label: 'Yours', count: rows.filter((r) => !r.shared).length });
	out.push({ id: 'starter', label: 'Starter', count: rows.filter((r) => r.shared).length });
	for (const { tag, count } of tagCounts(rows))
		out.push({ id: tagFilter(tag), label: tagLabel(tag), count });
	return out;
}

export function matchesFilter(row: Filterable, id: FilterId): boolean {
	if (id === ALL) return true;
	if (id === 'yours') return !row.shared;
	if (id === 'starter') return row.shared;
	const tag = filterTag(id);
	return tag === null ? true : row.tags.includes(tag);
}

/** A tag pill on a row: select that tag, or return to All when it is already selected. */
export const toggleTag = (current: FilterId, tag: string): FilterId =>
	current === tagFilter(tag) ? ALL : tagFilter(tag);

/** `?tag=behavioural` → the behavioural filter; anything else → All. */
export function filterFromQuery(params: { get(name: string): string | null }): FilterId {
	const tag = params.get('tag')?.trim().toLowerCase();
	return tag ? tagFilter(tag) : ALL;
}

/** Filter, then search the given text and the tags (case-insensitive). */
export function applyFilter<T extends Filterable>(
	rows: T[],
	id: FilterId,
	query: string,
	text: (r: T) => string
): T[] {
	const q = query.trim().toLowerCase();
	return rows.filter(
		(r) =>
			matchesFilter(r, id) &&
			(!q || text(r).toLowerCase().includes(q) || r.tags.some((t) => t.includes(q)))
	);
}
