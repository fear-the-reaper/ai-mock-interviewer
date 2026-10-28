// Vitest resolves Svelte's browser build (vite.config.ts), so SvelteKit's client env module
// expects the dev globals the app shell normally provides. Values come from .env at build time.
(globalThis as unknown as { __sveltekit_dev?: unknown }).__sveltekit_dev ??= { env: {} };

// jsdom has no ResizeObserver; Svelte's bind:clientWidth uses it (the progress chart).
if (typeof globalThis.ResizeObserver === 'undefined') {
	globalThis.ResizeObserver = class {
		observe() {}
		unobserve() {}
		disconnect() {}
	} as unknown as typeof ResizeObserver;
}
