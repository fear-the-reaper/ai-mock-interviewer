// Layout checks for the full-screen interview room (dev preview route; fakes only, no network).
// Run: npm run test:layout   (starts its own dev server on 5175)
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
	testDir: 'tests/layout',
	testMatch: '**/*.pw.ts',
	fullyParallel: true,
	reporter: 'list',
	use: { ...devices['Desktop Chrome'], baseURL: 'http://localhost:5175' },
	webServer: {
		command: 'npx vite dev --port 5175 --strictPort',
		url: 'http://localhost:5175/dev/room-preview',
		reuseExistingServer: true,
		timeout: 60_000
	}
});
