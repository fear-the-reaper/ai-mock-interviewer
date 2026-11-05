import { describe, test, expect } from 'vitest';
import { filterOptions } from './filters';
import { ASK_WHO, interviewType, splitTemplate, tagLabel, TEMPLATE_TAG } from './tags';

describe('interview types and labels (AMI-64)', () => {
	test('the five tags read as labels; other tags read as themselves', () => {
		expect(tagLabel('pd-interview')).toBe('PD interview');
		expect(tagLabel('resident-interview')).toBe('Resident interview');
		expect(tagLabel('faculty-interview')).toBe('Faculty interview');
		expect(tagLabel('chair-interview')).toBe('Chair interview');
		expect(tagLabel('img-residency-template')).toBe('IMG Residency Template');
		expect(tagLabel('behavioural')).toBe('behavioural');
		// the filter pills use them; the filter itself keeps the raw tag
		const opts = filterOptions([{ tags: ['pd-interview', 'residency'], shared: true }]);
		expect(opts.find((o) => o.id === 'tag:pd-interview')?.label).toBe('PD interview');
		expect(opts.find((o) => o.id === 'tag:residency')?.label).toBe('residency');
	});

	test('the interview type, and who you would ask', () => {
		expect(interviewType(['residency', 'img', 'chair-interview'])).toBe('chair-interview');
		expect(interviewType(['faculty-interview', 'pd-interview'])).toBe('pd-interview'); // display order
		expect(interviewType(['behavioural'])).toBeNull();
		expect(interviewType(undefined)).toBeNull();
		expect(ASK_WHO['resident-interview']).toBe('residents');
	});

	test('the template group is in type order, whatever the list order, and only there', () => {
		const t = (id: number, type: string) => ({
			id,
			tags: ['residency', 'img', TEMPLATE_TAG, type]
		});
		const rows = [
			{ id: 1, tags: ['behavioural'] },
			t(10, 'chair-interview'),
			t(11, 'resident-interview'),
			{ id: 2, tags: ['pd-interview', 'residency'] }, // a PD interview outside the template
			t(12, 'pd-interview'),
			t(13, 'faculty-interview')
		];
		const { template, rest } = splitTemplate(rows);
		expect(template.map((r) => r.id)).toEqual([12, 11, 13, 10]);
		expect(rest.map((r) => r.id)).toEqual([1, 2]);
	});
});
