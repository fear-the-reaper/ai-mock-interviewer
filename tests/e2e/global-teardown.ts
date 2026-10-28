import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { env, here, repoRoot, statePath } from './env';

// Deletes the throwaway users created by global setup (keeps a main user given via E2E_EMAIL).
export default async function globalTeardown() {
	// Storage states hold session tokens: never leave them on disk after the run.
	for (const f of ['auth.json', 'auth-nameless.json', 'auth-noprofile.json', 'auth-fresh.json', 'seed.json']) {
		fs.rmSync(statePath(f), { force: true });
	}
	const file = statePath('user.json');
	if (!fs.existsSync(file)) return;
	const { email, generated, extra = [] } = JSON.parse(fs.readFileSync(file, 'utf8')) as {
		email: string;
		generated: boolean;
		extra?: string[];
	};
	for (const e of [...(generated ? [email] : []), ...extra]) {
		spawnSync(path.join(repoRoot, 'backend', '.venv', 'bin', 'python'), [path.join(here, 'ensure_user.py'), 'delete'], {
			cwd: path.join(repoRoot, 'backend'),
			env: { ...process.env, E2E_EMAIL: e, E2E_PASSWORD: env.password || 'x' },
			encoding: 'utf8'
		});
	}
	fs.rmSync(file, { force: true });
}
