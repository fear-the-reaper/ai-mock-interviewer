import { chromium, expect, type Page } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { chromiumArgs, env, fixture, here, repoRoot, statePath } from './env';

export const seed = () =>
	JSON.parse(fs.readFileSync(statePath('seed.json'), 'utf8')) as {
		interviewId: number;
		questionIds: number[];
		rubricId: string;
		total: number;
		firstQuestion: string;
	};

/** Starts a session of an interview (the seeded one by default), opens the room and joins.
 *  Default path is the interview page's Start button; `E2E_START=api` uses `POST /api/sessions`.
 *  Returns the session id. */
export async function startSession(
	page: Page,
	interviewId: number = seed().interviewId,
	user: UserState = 'auth.json'
): Promise<string> {
	let id: string;
	if (process.env.E2E_START === 'api') {
		const r = await apiAs(user, 'POST', '/sessions', { interview_id: interviewId });
		if (r.status !== 201) throw new Error(`POST /sessions: ${r.status} ${JSON.stringify(r.body)}`);
		id = String((r.body as { id: string }).id);
		await page.goto(`/sessions/${id}/room`);
	} else {
		await page.goto(`/interviews/${interviewId}`);
		await page.getByTestId('start-session').click();
		await page.waitForURL(/\/sessions\/[^/]+\/room$/, { timeout: 60_000 });
		id = page.url().split('/').at(-2)!;
	}
	await join(page);
	return id;
}

/** "Before you start" (AMI-42): nothing connects until "Start interview", which waits for the mic. */
export async function join(page: Page) {
	const prejoin = page.getByTestId('prejoin');
	await expect(prejoin).toBeVisible({ timeout: 30_000 });
	await expect(prejoin.getByRole('heading', { name: 'Check your mic and camera' })).toBeVisible();
	await expect(page.getByTestId('headphones-note')).toBeVisible();
	const start = page.getByTestId('start-button');
	await expect(start).toHaveText('Start interview');
	await expect(start).toBeEnabled({ timeout: 30_000 });
	await start.click();
}

/** The red Leave button asks first (AMI-40). */
export async function leave(page: Page) {
	await page.getByTestId('end-button').click();
	await expect(page.getByTestId('leave-confirm')).toBeVisible();
	await page.getByTestId('leave-confirm-button').click();
}

/** "Maya · speaking|listening|thinking" (AMI-42): the state is the `interviewer` element's
 *  `data-state` (speaking | listening | thinking | joining). */
export const interviewer = (page: Page) => page.getByTestId('interviewer');

/** The large line in the room: the current question (the latest say of kind question, follow_up or
 *  clarify; the opening while it plays; "Preparing your feedback…" during the analysis). */
export const questionLine = (page: Page) => page.getByTestId('question');

/** Storage states written by global setup: the named seeded user; spec 07's account with a profile
 *  but no name in its token; spec 11's account without a profile; and the fresh named account with
 *  nothing of its own (specs 08 and 09b). */
export type UserState = 'auth.json' | 'auth-nameless.json' | 'auth-noprofile.json' | 'auth-fresh.json';

/** The starter rubric (migration 0002, fixed id). The starter questions and the starter interview
 *  "General interview" (migration 0003) have generated ids: look them up with `starterInterview`. */
export const STARTER_RUBRIC_ID = 'ffda1b09-0631-4f76-8c14-036436fe61b0';
export const STARTER_INTERVIEW_TITLE = 'General interview';

/** A row of `GET /api/interviews` (docs/wave10-product.md §2). */
export type InterviewRow = {
	id: number;
	title: string;
	interviewer_persona: string;
	question_ids: number[];
	question_count: number;
	rubric_id: string;
	tags: string[];
	shared: boolean;
	attempts: number;
};

export async function starterInterview(user: UserState): Promise<InterviewRow> {
	const r = await apiAs(user, 'GET', '/interviews');
	if (r.status !== 200) throw new Error(`GET /interviews: ${r.status} ${JSON.stringify(r.body)}`);
	const row = (r.body as InterviewRow[]).find((i) => i.shared && i.title === STARTER_INTERVIEW_TITLE);
	if (!row) throw new Error(`starter interview "${STARTER_INTERVIEW_TITLE}" not found: is migration 0003 applied?`);
	return row;
}

/** Calls the backend REST API as one of the global-setup users. Returns status and parsed body. */
export async function apiAs(
	user: UserState,
	method: 'GET' | 'POST' | 'PATCH' | 'DELETE',
	p: string,
	body?: unknown
): Promise<{ status: number; body: unknown }> {
	const r = await fetch(`${env.apiURL}/api${p}`, {
		method,
		headers: {
			Authorization: `Bearer ${accessTokenFromState(user)}`,
			...(body === undefined ? {} : { 'Content-Type': 'application/json' })
		},
		body: body === undefined ? undefined : JSON.stringify(body)
	});
	const text = await r.text();
	let parsed: unknown = text;
	try {
		parsed = text ? JSON.parse(text) : null;
	} catch {
		/* not JSON */
	}
	return { status: r.status, body: parsed };
}

/** The Supabase access token global setup stored in a user's browser state. */
function accessTokenFromState(file: UserState = 'auth.json'): string {
	const state = JSON.parse(fs.readFileSync(statePath(file), 'utf8')) as {
		origins: { localStorage: { name: string; value: string }[] }[];
	};
	for (const o of state.origins) {
		const item = o.localStorage.find((i) => i.name.endsWith('-auth-token'));
		if (item) return (JSON.parse(item.value) as { access_token: string }).access_token;
	}
	throw new Error(`no Supabase session in state/${file}`);
}

/** A JSON event the room's WebSocket received from the backend (protocol in IMPLEMENTATION_PLAN.md). */
export type ServerEvent = { event: string; [key: string]: unknown };

/** Records every JSON event the page's WebSockets receive. Attach before `startSession`; it keeps
 *  working across the navigation to the report page. Vite's HMR frames have no `event` key. */
export function recordEvents(page: Page): ServerEvent[] {
	const events: ServerEvent[] = [];
	page.on('websocket', (ws) => {
		ws.on('framereceived', ({ payload }) => {
			if (typeof payload !== 'string') return;
			try {
				const e = JSON.parse(payload) as unknown;
				if (e && typeof e === 'object' && typeof (e as ServerEvent).event === 'string') events.push(e as ServerEvent);
			} catch {
				/* not JSON */
			}
		});
	});
	return events;
}

/** `say` events of one kind (greeting, intro, question, follow_up, clarify, nudge, closing, feedback). */
export const says = (events: ServerEvent[], kind: string) =>
	events.filter((e) => e.event === 'say' && e.kind === kind).map((e) => String(e.text));

/** Makes the page's microphone scriptable. The room gets a mix of Chromium's fake mic (the looping
 *  answer.wav, behind a gain) and fixtures/speech.wav, played only when a spec calls `speak`.
 *  Call before `startSession`. */
export async function scriptableMic(page: Page) {
	const speechB64 = fs.readFileSync(fixture('speech.wav')).toString('base64');
	await page.addInitScript((b64: string) => {
		type MicHooks = { fileGain?: GainNode; speak?: () => number };
		const w = window as unknown as { __e2eMic: MicHooks };
		w.__e2eMic = {};
		const md = navigator.mediaDevices;
		const original = md.getUserMedia.bind(md);
		md.getUserMedia = async (constraints?: MediaStreamConstraints) => {
			const real = await original(constraints);
			if (!constraints?.audio) return real;
			const ctx = new AudioContext();
			const dest = ctx.createMediaStreamDestination();
			const fileGain = ctx.createGain();
			ctx.createMediaStreamSource(real).connect(fileGain).connect(dest);
			const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
			const speech = await ctx.decodeAudioData(bytes.buffer);
			w.__e2eMic = {
				fileGain,
				speak: () => {
					const src = ctx.createBufferSource();
					src.buffer = speech;
					src.connect(dest);
					src.start();
					return speech.duration;
				}
			};
			return dest.stream;
		};
	}, speechB64);
}

/** Turns the looping fake-file mic on or off (the scripted speech is unaffected). */
export async function setFileMic(page: Page, on: boolean) {
	const ok = await page.evaluate((v) => {
		const g = (window as unknown as { __e2eMic?: { fileGain?: GainNode } }).__e2eMic?.fileGain;
		if (!g) return false;
		g.gain.value = v ? 1 : 0;
		return true;
	}, on);
	if (!ok) throw new Error('scriptableMic is not installed or the mic is not open yet');
}

/** Plays fixtures/speech.wav (~19 s) into the mic now; returns its duration in seconds. */
export async function speak(page: Page): Promise<number> {
	const d = await page.evaluate(() => (window as unknown as { __e2eMic?: { speak?: () => number } }).__e2eMic?.speak?.());
	if (!d) throw new Error('scriptableMic is not installed or the mic is not open yet');
	return d;
}

/** Asserts the interviewer never showed "listening" between the closing line starting and the
 *  feedback line (BUGS.md #10: the state stays thinking while the feedback is prepared). A
 *  "listening" directly after an `interrupted` event, caused by the candidate talking over the
 *  closing, is tolerated. */
export function expectNoListeningBeforeFeedback(events: ServerEvent[]) {
	const closing = events.findIndex((e) => e.event === 'say' && e.kind === 'closing');
	const feedback = events.findIndex((e) => e.event === 'say' && e.kind === 'feedback');
	expect(closing, 'closing line').toBeGreaterThanOrEqual(0);
	expect(feedback, 'feedback line').toBeGreaterThan(closing);
	const spoken = events.findIndex((e, i) => i > closing && e.event === 'state' && e.state === 'saying');
	const window = events.slice(spoken >= 0 ? spoken : closing, feedback);
	const bad = window.filter(
		(e, i) => e.event === 'state' && e.state === 'listening' && window[i - 1]?.event !== 'interrupted'
	);
	expect(bad, `state events between closing and feedback: ${JSON.stringify(window.filter((e) => e.event === 'state'))}`).toHaveLength(0);
}

/** The backend's per-interview timing summary (backend/logs/interviews/<ts>_<id>.summary.json),
 *  written when the interview ends. Only readable when the backend runs on this machine with the
 *  default LOG_DIR; returns null otherwise. Polls briefly because it lands just after `ended`. */
export async function interviewSummary(id: string, waitMs = 15_000): Promise<Record<string, unknown> | null> {
	const dir = path.join(repoRoot, 'backend', 'logs', 'interviews');
	const deadline = Date.now() + waitMs;
	for (;;) {
		const name = fs.existsSync(dir) ? fs.readdirSync(dir).find((f) => f.endsWith(`_${id}.summary.json`)) : undefined;
		if (name) return JSON.parse(fs.readFileSync(path.join(dir, name), 'utf8')) as Record<string, unknown>;
		if (Date.now() > deadline) return null;
		await new Promise((r) => setTimeout(r, 500));
	}
}

/** Lines of the backend's per-interview log (backend/logs/interviews/<ts>_<id>.log) matching `re`
 *  whose timestamp lies in [fromMs, toMs] (epoch ms; the backend logs local time on this machine).
 *  Null when the log is not on this machine. */
export function interviewLogLines(id: string, re: RegExp, fromMs: number, toMs = Number.POSITIVE_INFINITY): string[] | null {
	const dir = path.join(repoRoot, 'backend', 'logs', 'interviews');
	const name = fs.existsSync(dir) ? fs.readdirSync(dir).find((f) => f.endsWith(`_${id}.log`)) : undefined;
	if (!name) return null;
	return fs
		.readFileSync(path.join(dir, name), 'utf8')
		.split('\n')
		.filter((line) => {
			if (!re.test(line)) return false;
			const at = new Date(line.slice(0, 23).replace(' ', 'T')).getTime();
			return at >= fromMs && at <= toMs;
		});
}

/** Re-prompts ("Call next_line now.") and give-ups the loop logged in a time window. */
export const REPROMPT_RE = /re-prompting Live|line never spoken after/;

/** Index of the first event at or after `from` matching `pred`, or -1. */
export const indexAfter = (events: ServerEvent[], from: number, pred: (e: ServerEvent) => boolean) => {
	if (from < 0) return -1;
	const i = events.slice(from).findIndex(pred);
	return i < 0 ? -1 : from + i;
};

/** Waits until the mic stream exists (the room opens it on Start). */
export async function waitForMic(page: Page) {
	await expect
		.poll(() => page.evaluate(() => Boolean((window as unknown as { __e2eMic?: { speak?: unknown } }).__e2eMic?.speak)), {
			timeout: 30_000
		})
		.toBe(true);
}

/** A row of `GET /api/sessions` (one attempt at an interview). */
export type HistoryRow = {
	id: string;
	interview_id: number | null;
	status: string;
	title: string | null;
	started_at: string;
	overall_score: number | null;
};

/** The user's sessions, newest first (up to `limit`), optionally of one interview. */
export async function sessionsOf(user: UserState, opts: { limit?: number; interviewId?: number } = {}): Promise<HistoryRow[]> {
	const q = new URLSearchParams({ limit: String(opts.limit ?? 200) });
	if (opts.interviewId !== undefined) q.set('interview_id', String(opts.interviewId));
	const r = await apiAs(user, 'GET', `/sessions?${q}`);
	if (r.status !== 200) throw new Error(`GET /sessions: ${r.status} ${JSON.stringify(r.body)}`);
	return r.body as HistoryRow[];
}

/** Runs one whole session of the seeded interview for the main user (the fake mic loops
 *  answer.wav) and waits for its report page. Returns the session id. */
export async function completeSession(page: Page, interviewId: number = seed().interviewId): Promise<string> {
	const id = await startSession(page, interviewId);
	await page.waitForURL(new RegExp(`/sessions/${id}/report`), { timeout: 420_000 });
	await expect(page.getByTestId('overall-score')).toContainText(/\d\.\d\s*\/ 5/, { timeout: 120_000 });
	return id;
}

/** The persona-written opening (Wave 10): a `say` of kind opening that ends by asking question 1.
 *  Once it has played and the interviewer listens, the room's line is question 1 alone. Pass the
 *  first question's text to check that line (the seeded interview: `seed().firstQuestion`). */
export async function expectOpening(page: Page, events: ServerEvent[], firstQuestion?: string) {
	await expect.poll(() => says(events, 'opening').length, { timeout: 60_000 }).toBeGreaterThanOrEqual(1);
	if (firstQuestion !== undefined) {
		await expect(questionLine(page)).toHaveText(firstQuestion, { timeout: 120_000 });
	}
}

/** The latest `progress` event: which question is open (the room no longer shows a counter). */
export function progress(events: ServerEvent[]): { position: number; total: number } | null {
	const e = [...events].reverse().find((x) => x.event === 'progress');
	return e ? { position: Number(e.position), total: Number(e.total) } : null;
}

/** Mirrors backend/app/brain.py `first_name`: the first word of the account name. */
export function firstName(full: string): string {
	const parts = full.replace(/[^\p{L}\p{N}_ '\-]/gu, ' ').trim().split(/\s+/);
	return (parts[0] ?? '').slice(0, 40);
}

/** A browser whose fake microphone plays silence; used by the inactivity spec. */
export async function silentContext() {
	const browser = await chromium.launch({
		headless: process.env.E2E_HEADLESS === '1',
		args: chromiumArgs(fixture('silence.wav'))
	});
	const ctx = await browser.newContext({
		storageState: statePath('auth.json'),
		baseURL: env.baseURL,
		permissions: ['microphone', 'camera']
	});
	return { ctx, close: () => browser.close() };
}

/** Deletes an account (and its rows) with the backend's secret key via ensure_user.py. */
export function deleteAccount(email: string) {
	spawnSync(path.join(repoRoot, 'backend', '.venv', 'bin', 'python'), [path.join(here, 'ensure_user.py'), 'delete'], {
		cwd: path.join(repoRoot, 'backend'),
		env: { ...process.env, E2E_EMAIL: email, E2E_PASSWORD: 'x' },
		encoding: 'utf8'
	});
}
