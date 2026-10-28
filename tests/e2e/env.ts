// Reads the e2e environment. Values come from the process environment, falling back to
// frontend/.env for the public Supabase values (git-ignored). Nothing is hardcoded.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const here = path.dirname(fileURLToPath(import.meta.url));
export const repoRoot = path.resolve(here, '..', '..');

function dotenv(file: string): Record<string, string> {
	const out: Record<string, string> = {};
	if (!fs.existsSync(file)) return out;
	for (const raw of fs.readFileSync(file, 'utf8').split('\n')) {
		const line = raw.trim();
		if (!line || line.startsWith('#')) continue;
		const eq = line.indexOf('=');
		if (eq < 0) continue;
		const key = line.slice(0, eq).trim();
		let value = line.slice(eq + 1).trim();
		const hash = value.search(/\s#/);
		if (hash >= 0) value = value.slice(0, hash).trim();
		out[key] = value.replace(/^['"]|['"]$/g, '');
	}
	return out;
}

const fe = dotenv(path.join(repoRoot, 'frontend', '.env'));
const get = (name: string, fallback?: string) => process.env[name] || fe[name] || fallback || '';

export const env = {
	baseURL: get('E2E_BASE_URL', 'http://localhost:5173'),
	apiURL: get('E2E_API_URL', 'http://localhost:8000'),
	supabaseURL: get('PUBLIC_SUPABASE_URL'),
	supabaseKey: get('PUBLIC_SUPABASE_ANON_KEY'),
	email: get('E2E_EMAIL'),
	password: get('E2E_PASSWORD'),
	// The account name the interviewer greets the candidate by (user_metadata.full_name). Passed
	// to ensure_user.py from here so the greeting spec and the account always agree.
	fullName: get('E2E_FULL_NAME', 'Avery Quinn')
};

export const statePath = (name: string) => path.join(here, 'state', name);
export const fixture = (name: string) => path.join(here, 'fixtures', name);

export const chromiumArgs = (wav: string) => [
	'--use-fake-device-for-media-stream',
	'--use-fake-ui-for-media-stream',
	`--use-file-for-fake-audio-capture=${wav}`,
	'--autoplay-policy=no-user-gesture-required'
];
