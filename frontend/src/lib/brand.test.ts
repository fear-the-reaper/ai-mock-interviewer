// @vitest-environment node
import { describe, test, expect } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { APP_NAME, pageTitle } from './brand';

const SRC = join(process.cwd(), 'src');
function files(dir: string): string[] {
	return readdirSync(dir).flatMap((name) => {
		const p = join(dir, name);
		return statSync(p).isDirectory() ? files(p) : [p];
	});
}

describe('the app is called AMI (AMI-65)', () => {
	test('titles read "{Page} · AMI"', () => {
		expect(APP_NAME).toBe('AMI');
		expect(pageTitle('Interviews')).toBe('Interviews · AMI');
		expect(pageTitle('Interview room')).toBe('Interview room · AMI');
	});

	test('the old product name is gone from src/', () => {
		const old = ['Mock', 'Interviewer'].join(' '); // spelled apart, so this file doesn't match
		const hits = files(SRC).filter((f) => readFileSync(f, 'utf8').includes(old));
		expect(hits).toEqual([]);
	});

	test('every page sets its title through the brand: "AMI" at home, "{Page} · AMI" elsewhere', () => {
		const pages = files(join(SRC, 'routes')).filter((f) => f.endsWith('+page.svelte'));
		expect(pages.length).toBeGreaterThan(15);
		for (const f of pages) {
			const title = /<svelte:head\s*>\s*<title>\s*([\s\S]*?)\s*<\/title>\s*<\/svelte:head\s*>/.exec(
				readFileSync(f, 'utf8')
			)?.[1];
			const rel = f.slice(SRC.length);
			if (rel === '/routes/+page.svelte') expect(title, rel).toBe('{APP_NAME}');
			else expect(title?.replace(/\s+/g, ' '), rel).toMatch(/^\{pageTitle\(.*\)\}$/);
		}
	});
});
