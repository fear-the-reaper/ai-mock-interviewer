import { describe, test, expect } from 'vitest';
import {
	ALL,
	applyFilter,
	filterFromQuery,
	filterOptions,
	filterTag,
	matchesFilter,
	tagFilter,
	toggleTag
} from './filters';

const rows = [
	{ title: 'General interview', tags: ['behavioural', 'general'], shared: true },
	{ title: 'Backend final', tags: ['system design', 'backend', 'behavioural'], shared: false },
	{ title: 'Product sense', tags: ['product'], shared: false },
	{ title: 'Starter tagged', tags: ['starter'], shared: false }
];

describe('filter pills', () => {
	test('All, Yours, Starter, then tags by count then name, with counts', () => {
		expect(filterOptions(rows, { yours: true }).map((o) => `${o.label} ${o.count}`)).toEqual([
			'All 4',
			'Yours 3',
			'Starter 1',
			'behavioural 2',
			'backend 1',
			'general 1',
			'product 1',
			'starter 1',
			'system design 1'
		]);
		expect(filterOptions(rows).map((o) => o.id)).not.toContain('yours');
	});

	test('a tag called "starter" stays a tag, separate from the Starter pill', () => {
		expect(applyFilter(rows, 'starter', '', (r) => r.title).map((r) => r.title)).toEqual([
			'General interview'
		]);
		expect(applyFilter(rows, tagFilter('starter'), '', (r) => r.title).map((r) => r.title)).toEqual(
			['Starter tagged']
		);
	});

	test('a row tag pill selects that tag; clicking it again returns to All', () => {
		let f = toggleTag(ALL, 'behavioural');
		expect(f).toBe(tagFilter('behavioural'));
		expect(filterTag(f)).toBe('behavioural');
		expect(rows.filter((r) => matchesFilter(r, f))).toHaveLength(2);
		f = toggleTag(f, 'behavioural');
		expect(f).toBe(ALL);
		expect(toggleTag(tagFilter('product'), 'backend')).toBe(tagFilter('backend'));
	});

	test('Yours and Starter split own and shared rows', () => {
		expect(rows.filter((r) => matchesFilter(r, 'yours'))).toHaveLength(3);
		expect(rows.filter((r) => matchesFilter(r, 'starter'))).toHaveLength(1);
	});

	test('search matches the text or a tag, inside the current filter', () => {
		const text = (r: (typeof rows)[number]) => r.title;
		expect(applyFilter(rows, ALL, 'final', text).map((r) => r.title)).toEqual(['Backend final']);
		expect(applyFilter(rows, ALL, 'PROD', text).map((r) => r.title)).toEqual(['Product sense']);
		expect(applyFilter(rows, 'yours', 'general', text)).toEqual([]);
	});

	test('?tag= opens the page already filtered', () => {
		expect(filterFromQuery(new URLSearchParams('tag=System%20Design'))).toBe(
			tagFilter('system design')
		);
		expect(filterFromQuery(new URLSearchParams(''))).toBe(ALL);
		expect(filterFromQuery(new URLSearchParams('tag='))).toBe(ALL);
	});
});
