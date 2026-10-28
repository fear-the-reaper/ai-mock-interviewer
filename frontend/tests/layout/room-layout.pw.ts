// The room must never scroll: not the document, and no element inside it. The question, your
// self-view, the mic and camera buttons and End interview must be fully on screen at every size,
// and the self-view never covers the question ("question first", docs/design/redesign.md).
import { test, expect, type Page } from '@playwright/test';

const SIZES = [
	{ name: 'phone 390x844', width: 390, height: 844 },
	{ name: 'small phone 360x740', width: 360, height: 740 },
	{ name: 'tablet portrait 768x1024', width: 768, height: 1024 },
	{ name: 'phone landscape 844x390', width: 844, height: 390 },
	{ name: 'laptop 1440x900', width: 1440, height: 900 },
	{ name: 'desktop 1920x1080', width: 1920, height: 1080 },
	{ name: 'wide 2560x1440', width: 2560, height: 1440 }
];
const STATES = ['opening', 'speaking', 'listening', 'thinking', 'followup', 'feedback'];

async function scrollers(page: Page) {
	return page.evaluate(() => {
		const doc = document.scrollingElement!;
		const out: string[] = [];
		if (doc.scrollWidth > innerWidth)
			out.push(`document scrollWidth ${doc.scrollWidth} > ${innerWidth}`);
		if (doc.scrollHeight > innerHeight)
			out.push(`document scrollHeight ${doc.scrollHeight} > ${innerHeight}`);
		for (const el of document.querySelectorAll<HTMLElement>('body *')) {
			const cs = getComputedStyle(el);
			const scrollX = /(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1;
			const scrollY = /(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 1;
			if ((scrollX || scrollY) && !el.closest('details:not([open])'))
				out.push(
					`${el.tagName.toLowerCase()}.${el.className} scrolls (${scrollX ? 'x' : ''}${scrollY ? 'y' : ''})`
				);
		}
		return out;
	});
}

async function inViewport(page: Page, testid: string) {
	const box = await page.getByTestId(testid).boundingBox();
	const vp = page.viewportSize()!;
	expect(box, `${testid} rendered`).not.toBeNull();
	expect(box!.x, `${testid} left edge`).toBeGreaterThanOrEqual(0);
	expect(box!.y, `${testid} top edge`).toBeGreaterThanOrEqual(0);
	expect(box!.x + box!.width, `${testid} right edge`).toBeLessThanOrEqual(vp.width + 0.5);
	expect(box!.y + box!.height, `${testid} bottom edge`).toBeLessThanOrEqual(vp.height + 0.5);
}

for (const size of SIZES) {
	test(`room never scrolls and keeps the question, you and the controls on screen: ${size.name}`, async ({
		page
	}) => {
		await page.setViewportSize({ width: size.width, height: size.height });
		for (const state of STATES) {
			await page.goto(`/dev/room-preview?state=${state}`);
			await page.getByTestId('question-card').waitFor();
			await page.waitForTimeout(450); // past the 170 ms swap
			expect(await scrollers(page), `${state}: nothing scrolls`).toEqual([]);
			await inViewport(page, 'question-card');
			await inViewport(page, 'question');
			await inViewport(page, 'control-bar');
			await inViewport(page, 'end-button');
			await inViewport(page, 'self-view');
			const card = (await page.getByTestId('question-card').boundingBox())!;
			const self = (await page.getByTestId('self-view').boundingBox())!;
			const apart =
				card.x + card.width <= self.x ||
				self.x + self.width <= card.x ||
				card.y + card.height <= self.y ||
				self.y + self.height <= card.y;
			expect(apart, `${state}: the self-view never covers the question`).toBe(true);
			// the question is never clipped by its column
			const clipped = await page
				.getByTestId('question')
				.evaluate(
					(el) =>
						el.getBoundingClientRect().bottom > el.parentElement!.getBoundingClientRect().bottom + 1
				);
			expect(clipped, `${state}: the question fits its column`).toBe(false);
		}
	});
}

test('Before you start: no horizontal scroll at 390 px', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/dev/room-preview?state=prejoin');
	await page.getByTestId('start-button').waitFor();
	const wide = await page.evaluate(() => document.scrollingElement!.scrollWidth > innerWidth);
	expect(wide).toBe(false);
	const inner = await page.getByTestId('prejoin').evaluate((el) => el.scrollWidth > el.clientWidth);
	expect(inner).toBe(false);
});

// BUGS.md #16: past 1440 px both screens stop growing and centre, so the two columns stay together
// instead of drifting to opposite edges. At 1440 the layout is exactly what it was.
async function together(page: Page, leftId: string, rightId: string) {
	const vw = page.viewportSize()!.width;
	const a = (await page.getByTestId(leftId).boundingBox())!;
	const b = (await page.getByTestId(rightId).boundingBox())!;
	const gap = b.x - (a.x + a.width);
	expect(gap, `${leftId} sits left of ${rightId}`).toBeGreaterThan(0);
	expect(gap, `${leftId} and ${rightId} stay together`).toBeLessThanOrEqual(240);
	const left = a.x;
	const right = vw - (b.x + b.width);
	expect(
		Math.abs(left - right),
		`${leftId} + ${rightId} centred (${left} | ${right})`
	).toBeLessThanOrEqual(48);
	if (vw === 1440) expect(a.x, 'the 1440 layout is unchanged').toBe(96);
}

for (const vp of [
	{ width: 1440, height: 900 },
	{ width: 1920, height: 1080 },
	{ width: 2560, height: 1440 }
]) {
	test(`wide screens keep the columns together: ${vp.width}x${vp.height}`, async ({ page }) => {
		await page.setViewportSize(vp);
		await page.goto('/dev/room-preview?state=prejoin');
		await page.getByTestId('start-button').waitFor();
		expect(await scrollers(page), 'Before you start: nothing scrolls').toEqual([]);
		await inViewport(page, 'start-button');
		await together(page, 'prejoin-text', 'self-view');

		await page.goto('/dev/room-preview?state=listening');
		await page.getByTestId('question-card').waitFor();
		await page.waitForTimeout(450); // past the 170 ms swap
		await together(page, 'question-card', 'self-view');
	});
}
