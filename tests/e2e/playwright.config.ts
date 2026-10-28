import { defineConfig, devices } from '@playwright/test';
import { chromiumArgs, env, fixture, statePath } from './env';

// Headed Chromium with a fake microphone fed from fixtures/answer.wav (looped by Chromium).
// One worker: one Gemini Live session at a time. Runs against `make dev` (or the ports in
// E2E_BASE_URL / E2E_API_URL); it starts no servers itself.
export default defineConfig({
	testDir: '.',
	testMatch: /\d\d-.*\.spec\.ts/,
	globalSetup: './global-setup.ts',
	globalTeardown: './global-teardown.ts',
	timeout: 240_000,
	expect: { timeout: 30_000 },
	workers: 1,
	retries: 0,
	reporter: [['list'], ['html', { open: 'never' }]],
	use: {
		baseURL: env.baseURL,
		headless: process.env.E2E_HEADLESS === '1',
		storageState: statePath('auth.json'),
		trace: 'retain-on-failure',
		video: 'retain-on-failure',
		permissions: ['microphone', 'camera'],
		launchOptions: { args: chromiumArgs(fixture('answer.wav')) }
	},
	projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }]
});
