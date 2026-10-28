import { describe, test, expect } from 'vitest';
import { COUNTRY_CODES, countryOptions, isCountryCode } from './countries';

describe('countries', () => {
	test('all 249 assigned ISO 3166-1 alpha-2 codes, unique and uppercase', () => {
		expect(COUNTRY_CODES).toHaveLength(249);
		expect(new Set(COUNTRY_CODES).size).toBe(249);
		expect(COUNTRY_CODES.every((c) => /^[A-Z]{2}$/.test(c))).toBe(true);
		expect(isCountryCode('PK')).toBe(true);
		expect(isCountryCode('pk')).toBe(false);
	});
	test('options are named and sorted for the locale', () => {
		const opts = countryOptions('en');
		expect(opts.find((o) => o.code === 'PK')?.name).toBe('Pakistan');
		const names = opts.map((o) => o.name);
		expect([...names].sort(new Intl.Collator('en').compare)).toEqual(names);
	});
});
