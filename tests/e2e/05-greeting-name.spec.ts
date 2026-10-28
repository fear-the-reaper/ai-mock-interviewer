import { test, expect } from '@playwright/test';
import { env } from './env';
import { firstName, leave, questionLine, recordEvents, says, startSession } from './helpers';

const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

test("the opening greets the candidate by the account's first name, not the surname", async ({ page }) => {
	const name = firstName(env.fullName);
	expect(name, 'E2E_FULL_NAME must contain a first name').not.toBe('');
	const events = recordEvents(page);
	await startSession(page);
	await expect.poll(() => says(events, 'opening').length, { timeout: 60_000 }).toBeGreaterThanOrEqual(1);
	const opening = says(events, 'opening')[0];
	// docs/wave10-product.md §3: the persona-written opening greets the candidate by first name.
	expect(opening).toMatch(new RegExp(`\\b${escapeRegExp(name)}\\b`));
	const surname = env.fullName.trim().split(/\s+/).slice(1).join(' ');
	if (surname) expect(opening, 'only the first name is spoken').not.toContain(surname);
	// While the opening plays, it is the room's line.
	await expect(questionLine(page)).toContainText(name, { timeout: 30_000 });
	await leave(page);
});
