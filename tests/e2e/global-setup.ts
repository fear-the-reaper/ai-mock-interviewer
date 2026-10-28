import { chromium, type FullConfig } from '@playwright/test';
import { createClient, type Session } from '@supabase/supabase-js';
import { spawnSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { env, here, repoRoot, statePath } from './env';

// Wave 10 (docs/wave10-product.md §2): two questions from the library, one interview template
// with a persona, and the main user's own rubric. Two graded questions keep a full run short; the
// persona-written opening (no intro stage) introduces the interview and asks question 1.
export const questions = [
	{
		question: 'Tell me about a challenge you faced at work and how you handled it.',
		key_points: ['Concrete situation', 'Their own actions', 'Outcome'],
		tags: ['behavioural']
	},
	{
		question: 'Describe a time you disagreed with a teammate. What happened?',
		key_points: ["The other person's view", 'How they communicated', 'How it was resolved'],
		tags: ['behavioural', 'teamwork']
	}
];
export const interview = {
	title: 'E2E general',
	interviewer_persona:
		'Sam, a calm and friendly hiring manager at a small software company. Speaks plainly and keeps things moving.',
	tags: ['behavioural', 'e2e']
};
export const rubric = {
	title: 'E2E rubric',
	criteria: [
		{ id: 'relevance', name: 'Relevance', weight: 2, description: 'Answers the question with specifics' },
		{ id: 'clarity', name: 'Communication', weight: 1, description: 'Structured and concise' }
	]
};

type UserOpts = { noName?: boolean; noProfile?: boolean };

function ensureUser(action: 'create' | 'delete', email: string, password: string, opts: UserOpts = {}) {
	const args = [
		path.join(here, 'ensure_user.py'),
		action,
		...(opts.noName ? ['--no-name'] : []),
		...(opts.noProfile ? ['--no-profile'] : [])
	];
	const r = spawnSync(path.join(repoRoot, 'backend', '.venv', 'bin', 'python'), args, {
		cwd: path.join(repoRoot, 'backend'),
		env: { ...process.env, E2E_EMAIL: email, E2E_PASSWORD: password, E2E_FULL_NAME: env.fullName },
		encoding: 'utf8'
	});
	if (r.status !== 0) throw new Error(`ensure_user ${action} failed: ${r.stderr || r.stdout}`);
}

const throwaway = () => ({
	email: `e2e-${crypto.randomBytes(4).toString('hex')}@example.com`,
	password: crypto.randomBytes(18).toString('base64url')
});

/** Creates (or updates) the user, signs in with supabase-js and returns the session. */
async function signedInUser(email: string, password: string, opts: UserOpts = {}) {
	ensureUser('create', email, password, opts);
	const sb = createClient(env.supabaseURL, env.supabaseKey, { auth: { persistSession: false } });
	const { data, error } = await sb.auth.signInWithPassword({ email, password });
	if (error || !data.session) {
		throw new Error(
			`e2e sign-in failed: ${error?.message ?? 'no session'}. Enable Email under Authentication → Providers in the Supabase dashboard.`
		);
	}
	return data.session;
}

/** Puts a Supabase session into the app origin's localStorage and saves it as a storage state. */
async function saveStorageState(baseURL: string, session: Session, file: string) {
	const browser = await chromium.launch();
	const page = await browser.newPage();
	await page.goto(baseURL);
	const projectRef = new URL(env.supabaseURL).host.split('.')[0];
	await page.evaluate(
		([key, value]) => localStorage.setItem(key, value),
		[`sb-${projectRef}-auth-token`, JSON.stringify(session)] as const
	);
	await page.context().storageState({ path: statePath(file) });
	await browser.close();
}

export default async function globalSetup(config: FullConfig) {
	for (const [k, v] of Object.entries({ PUBLIC_SUPABASE_URL: env.supabaseURL, PUBLIC_SUPABASE_ANON_KEY: env.supabaseKey })) {
		if (!v) throw new Error(`${k} is not set (process env or frontend/.env)`);
	}
	fs.mkdirSync(statePath(''), { recursive: true });
	const baseURL = (config.projects[0].use.baseURL as string) ?? env.baseURL;

	// Main user: from E2E_EMAIL / E2E_PASSWORD, else a throwaway one. Named, with a profile, seeded.
	// The other accounts are always throwaway: nameless (profile row, no name in the token; spec 07),
	// no profile (spec 11's gate) and fresh (named, profile, nothing of its own; specs 08 and 09b).
	// Teardown deletes every generated user, and with them their rows (on delete cascade).
	const generated = !env.email || !env.password;
	const main = generated ? throwaway() : { email: env.email, password: env.password };
	const nameless = throwaway();
	const noProfile = throwaway();
	const fresh = throwaway();
	fs.writeFileSync(
		statePath('user.json'),
		JSON.stringify({ email: main.email, generated, extra: [nameless.email, noProfile.email, fresh.email] })
	);

	const session = await signedInUser(main.email, main.password);
	// Used immediately on purpose: guards BUGS.md #1 (the backend must tolerate clock skew on `iat`).
	const token = session.access_token;

	const post = async (p: string, body: unknown) => {
		const r = await fetch(`${env.apiURL}/api${p}`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
			body: JSON.stringify(body)
		});
		if (!r.ok) throw new Error(`POST ${p}: ${r.status} ${await r.text()}`);
		return r.json() as Promise<{ id: string | number }>;
	};
	const r = await post('/rubrics', rubric); // body is the rubric JSON itself (backend/app/routes/api.py)
	const questionIds: number[] = [];
	for (const q of questions) questionIds.push(Number((await post('/questions', q)).id));
	const iv = await post('/interviews', { ...interview, question_ids: questionIds, rubric_id: String(r.id) });
	fs.writeFileSync(
		statePath('seed.json'),
		JSON.stringify({
			interviewId: Number(iv.id),
			questionIds,
			rubricId: String(r.id),
			total: questions.length,
			firstQuestion: questions[0].question
		})
	);
	await saveStorageState(baseURL, session, 'auth.json');

	await saveStorageState(baseURL, await signedInUser(nameless.email, nameless.password, { noName: true }), 'auth-nameless.json');
	await saveStorageState(baseURL, await signedInUser(noProfile.email, noProfile.password, { noProfile: true }), 'auth-noprofile.json');
	await saveStorageState(baseURL, await signedInUser(fresh.email, fresh.password), 'auth-fresh.json');
}
