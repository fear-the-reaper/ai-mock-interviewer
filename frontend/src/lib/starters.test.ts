import { describe, test, expect } from 'vitest';
import { ownFirst, starterPick } from './starters';

const row = (id: string, shared?: boolean) => ({ id, data: {}, created_at: '', shared });

describe('starters', () => {
	test('preselects the first starter only when the user has none of their own', () => {
		expect(starterPick([row('s1', true), row('s2', true)])).toBe('s1');
		expect(starterPick([row('s1', true), row('mine', false)])).toBe('');
		expect(starterPick([row('legacy')])).toBe('');
		expect(starterPick([])).toBe('');
	});
	test('lists own rows before starters', () => {
		expect(ownFirst([row('s1', true), row('a'), row('b', false)]).map((r) => r.id)).toEqual([
			'a',
			'b',
			's1'
		]);
	});
});
