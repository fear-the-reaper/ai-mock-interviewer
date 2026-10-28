Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-02: Frontend scaffold: SvelteKit, Supabase client, env, vitest (2 pts, blocked by: none)

**Agent:** frontend-developer · **Wave:** 1 · **Owns:** `frontend/` only. Do not touch `backend/`.

## Summary

Create the `frontend/` SvelteKit (TypeScript) project with vitest, eslint and prettier; add the Supabase browser client, an authenticated `fetch` wrapper for the backend REST API, the `.env.example`, a root layout that exposes auth state, and wire `npm run dev` (port 5173) into the root `Makefile` `dev` target alongside the backend on port 8000. Later frontend tickets (AMI-12, 13, 17, 18) build on these files and import paths.

## Implementation Steps

1. **Scaffold the project**
   - From the repo root:
     ```bash
     npx sv create frontend --template minimal --types ts --no-add-ons --no-install
     cd frontend
     npx sv add vitest eslint prettier --no-install
     npm install
     npm install @supabase/supabase-js
     npm install -D ws @types/ws jsdom @testing-library/svelte
     ```
     If `sv` is unavailable, `npm create svelte@latest frontend` with the same choices (Skeleton project, TypeScript, ESLint, Prettier, Vitest).
   - In `frontend/vite.config.ts` set the dev server port and the vitest environment:
     ```ts
     import { sveltekit } from '@sveltejs/kit/vite';
     import { defineConfig } from 'vitest/config';

     export default defineConfig({
       plugins: [sveltekit()],
       server: { port: 5173, strictPort: true },
       test: {
         include: ['src/**/*.{test,spec}.ts'],
         environment: 'jsdom',
         globals: true
       }
     });
     ```
   - `frontend/package.json` scripts must contain: `dev`, `build`, `preview`, `check` (`svelte-kit sync && svelte-check --tsconfig ./tsconfig.json`), `lint` (`prettier --check . && eslint .`), `format`, `test` (`vitest run`), `test:watch` (`vitest`).

2. **Environment file**
   - Create `frontend/.env.example`:
     ```dotenv
     PUBLIC_SUPABASE_URL=https://YOUR-PROJECT.supabase.co
     PUBLIC_SUPABASE_ANON_KEY=YOUR-ANON-KEY
     PUBLIC_API_URL=http://localhost:8000
     PUBLIC_WS_URL=ws://localhost:8000/ws/call
     ```
   - Add `frontend/.env` to `.gitignore` (SvelteKit's default `.gitignore` already ignores `.env` and `.env.*` except `.env.example`; verify).

3. **Supabase client** — `frontend/src/lib/supabase.ts`
   ```ts
   import { createClient, type SupabaseClient } from '@supabase/supabase-js';
   import { PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY } from '$env/static/public';

   let client: SupabaseClient | null = null;

   export function supabase(): SupabaseClient {
     if (!client) {
       client = createClient(PUBLIC_SUPABASE_URL, PUBLIC_SUPABASE_ANON_KEY, {
         auth: { persistSession: true, autoRefreshToken: true }
       });
     }
     return client;
   }

   export async function accessToken(): Promise<string | null> {
     const { data } = await supabase().auth.getSession();
     return data.session?.access_token ?? null;
   }
   ```

4. **Authenticated API wrapper** — `frontend/src/lib/api.ts`
   - Adds `Authorization: Bearer <token>` from the Supabase session, prefixes `PUBLIC_API_URL`, and turns non-2xx responses into an `ApiError` carrying the backend's `{"detail": "..."}`.
   ```ts
   import { PUBLIC_API_URL } from '$env/static/public';
   import { accessToken } from './supabase';

   export class ApiError extends Error {
     constructor(public status: number, public detail: string) {
       super(`${status}: ${detail}`);
     }
   }

   export type TokenSource = () => Promise<string | null>;

   export function makeApi(baseUrl: string, getToken: TokenSource, fetchFn: typeof fetch = fetch) {
     async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
       const token = await getToken();
       const headers: Record<string, string> = { Accept: 'application/json' };
       if (token) headers['Authorization'] = `Bearer ${token}`;
       if (body !== undefined) headers['Content-Type'] = 'application/json';
       const res = await fetchFn(`${baseUrl}/api${path}`, {
         method,
         headers,
         body: body === undefined ? undefined : JSON.stringify(body)
       });
       if (!res.ok) {
         let detail = res.statusText;
         try {
           const j = await res.json();
           if (typeof j?.detail === 'string') detail = j.detail;
         } catch {
           /* non-JSON error body */
         }
         throw new ApiError(res.status, detail);
       }
       if (res.status === 204) return undefined as T;
       return (await res.json()) as T;
     }
     return {
       get: <T>(path: string) => request<T>('GET', path),
       post: <T>(path: string, body: unknown) => request<T>('POST', path, body),
       del: <T = void>(path: string) => request<T>('DELETE', path)
     };
   }

   export const api = makeApi(PUBLIC_API_URL, accessToken);
   ```

5. **Root layout with auth state** — `frontend/src/routes/+layout.ts` and `+layout.svelte`
   - `+layout.ts`: `export const ssr = false;` (the app is a browser client; audio and Supabase session live in the browser).
   - `frontend/src/lib/auth.ts`: a Svelte store of the current session.
     ```ts
     import { writable } from 'svelte/store';
     import type { Session } from '@supabase/supabase-js';
     import { supabase } from './supabase';

     export const session = writable<Session | null>(null);
     export const authReady = writable(false);

     export function startAuthListener(): () => void {
       supabase()
         .auth.getSession()
         .then(({ data }) => {
           session.set(data.session);
           authReady.set(true);
         });
       const { data } = supabase().auth.onAuthStateChange((_e, s) => session.set(s));
       return () => data.subscription.unsubscribe();
     }
     ```
   - `+layout.svelte`: starts the listener on mount, shows a nav (`/banks`, `/rubrics`, `/interviews/new`, Sign out / Sign in) and renders `<slot />` (or `{@render children()}` on Svelte 5).
     ```svelte
     <script lang="ts">
       import { onMount } from 'svelte';
       import { session, startAuthListener } from '$lib/auth';
       import { supabase } from '$lib/supabase';
       onMount(() => startAuthListener());
     </script>

     <nav>
       <a href="/interviews/new">New interview</a>
       <a href="/banks">Banks</a>
       <a href="/rubrics">Rubrics</a>
       {#if $session}
         <button on:click={() => supabase().auth.signOut()}>Sign out</button>
       {:else}
         <a href="/login">Sign in</a>
       {/if}
     </nav>
     <main><slot /></main>
     ```
   - `frontend/src/routes/+page.svelte`: one line linking to `/interviews/new`.

6. **Makefile wiring (root `Makefile`, shared with AMI-01)**
   - AMI-01 creates the root `Makefile`. Add or merge this `dev` target so it starts both processes and stops both on Ctrl-C:
     ```make
     dev:
     	@trap 'kill 0' INT TERM; \
     	( cd backend && uvicorn app.main:app --reload --port 8000 ) & \
     	( cd frontend && npm run dev -- --port 5173 ) & \
     	wait
     ```
   - Also add `frontend-test: cd frontend && npm test` and make `test` depend on it (coordinate with AMI-01 so the Makefile has one `test` target that runs backend pytest then frontend vitest).

7. **DECISIONS.md entry** (through the Manager): "Frontend is CSR-only (`ssr = false`) because the room needs AudioContext/AudioWorklet and the Supabase session lives in the browser."

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `frontend/` (scaffold) | Create | SvelteKit TS project with vitest, eslint, prettier |
| `frontend/vite.config.ts` | Modify | Port 5173, vitest jsdom env |
| `frontend/package.json` | Modify | Scripts: dev, build, check, lint, test; deps `@supabase/supabase-js`, dev deps `ws`, `jsdom`, `@testing-library/svelte` |
| `frontend/.env.example` | Create | `PUBLIC_SUPABASE_URL`, `PUBLIC_SUPABASE_ANON_KEY`, `PUBLIC_API_URL`, `PUBLIC_WS_URL` |
| `frontend/src/lib/supabase.ts` | Create | Lazy Supabase client + `accessToken()` |
| `frontend/src/lib/api.ts` | Create | `makeApi` factory, `api` singleton, `ApiError` |
| `frontend/src/lib/auth.ts` | Create | `session` store, `startAuthListener()` |
| `frontend/src/routes/+layout.ts` | Create | `ssr = false` |
| `frontend/src/routes/+layout.svelte` | Create | Nav + auth state |
| `frontend/src/routes/+page.svelte` | Create | Landing link |
| `Makefile` | Modify | `dev` runs backend + frontend; `test` runs vitest after pytest |

## Tests

### File: `frontend/src/lib/api.test.ts`

```ts
import { describe, test, expect, vi } from 'vitest';
import { makeApi, ApiError } from './api';

function fakeFetch(status: number, body: unknown) {
  return vi.fn(async (_url: string, _init?: RequestInit) => {
    return {
      ok: status >= 200 && status < 300,
      status,
      statusText: 'STATUS',
      json: async () => body
    } as unknown as Response;
  });
}

describe('makeApi', () => {
  test('prefixes /api, adds bearer token and JSON headers', async () => {
    const f = fakeFetch(200, { id: 'abc' });
    const api = makeApi('http://localhost:8000', async () => 'tok', f as unknown as typeof fetch);
    const out = await api.post<{ id: string }>('/interviews', { bank_id: 'b', rubric_id: 'r' });
    expect(out).toEqual({ id: 'abc' });
    const [url, init] = f.mock.calls[0];
    expect(url).toBe('http://localhost:8000/api/interviews');
    expect(init?.method).toBe('POST');
    expect((init?.headers as Record<string, string>)['Authorization']).toBe('Bearer tok');
    expect((init?.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(init?.body).toBe(JSON.stringify({ bank_id: 'b', rubric_id: 'r' }));
  });

  test('omits Authorization when there is no session', async () => {
    const f = fakeFetch(200, []);
    const api = makeApi('http://x', async () => null, f as unknown as typeof fetch);
    await api.get('/banks');
    const [, init] = f.mock.calls[0];
    expect((init?.headers as Record<string, string>)['Authorization']).toBeUndefined();
  });

  test('throws ApiError with backend detail on non-2xx', async () => {
    const f = fakeFetch(404, { detail: 'report not ready' });
    const api = makeApi('http://x', async () => 'tok', f as unknown as typeof fetch);
    await expect(api.get('/interviews/1/report')).rejects.toMatchObject({
      status: 404,
      detail: 'report not ready'
    });
    await expect(api.get('/interviews/1/report')).rejects.toBeInstanceOf(ApiError);
  });

  test('falls back to statusText when the error body is not JSON', async () => {
    const f = vi.fn(async () => ({
      ok: false,
      status: 500,
      statusText: 'Internal Server Error',
      json: async () => {
        throw new Error('not json');
      }
    })) as unknown as typeof fetch;
    const api = makeApi('http://x', async () => null, f);
    await expect(api.get('/banks')).rejects.toMatchObject({ detail: 'Internal Server Error' });
  });
});
```

### File: `frontend/src/lib/auth.test.ts`

```ts
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { get } from 'svelte/store';

const getSession = vi.fn();
const onAuthStateChange = vi.fn();
vi.mock('./supabase', () => ({
  supabase: () => ({ auth: { getSession, onAuthStateChange } })
}));

import { session, authReady, startAuthListener } from './auth';

describe('startAuthListener', () => {
  beforeEach(() => {
    session.set(null);
    authReady.set(false);
    getSession.mockReset();
    onAuthStateChange.mockReset();
  });

  test('loads the current session and marks auth ready', async () => {
    getSession.mockResolvedValue({ data: { session: { access_token: 't' } } });
    onAuthStateChange.mockReturnValue({ data: { subscription: { unsubscribe: vi.fn() } } });
    startAuthListener();
    await new Promise((r) => setTimeout(r, 0));
    expect(get(session)).toEqual({ access_token: 't' });
    expect(get(authReady)).toBe(true);
  });

  test('updates the store on auth state change and unsubscribes on cleanup', async () => {
    getSession.mockResolvedValue({ data: { session: null } });
    const unsubscribe = vi.fn();
    let handler: (e: string, s: unknown) => void = () => {};
    onAuthStateChange.mockImplementation((h) => {
      handler = h;
      return { data: { subscription: { unsubscribe } } };
    });
    const stop = startAuthListener();
    handler('SIGNED_IN', { access_token: 'new' });
    expect(get(session)).toEqual({ access_token: 'new' });
    stop();
    expect(unsubscribe).toHaveBeenCalled();
  });
});
```

Note: vitest resolves `$env/static/public` through the SvelteKit plugin; `.env` must exist locally (copy `.env.example`) or the import fails at test time. Add `frontend/.env` creation to the README setup (AMI-21).

## Acceptance Criteria

- [ ] `cd frontend && npm run dev` serves on http://localhost:5173 and the nav renders
- [ ] `.env.example` lists exactly the four `PUBLIC_*` variables from the Shared Contracts
- [ ] `src/lib/supabase.ts`, `src/lib/api.ts`, `src/lib/auth.ts` exist with the exported names above
- [ ] `make dev` starts backend (8000) and frontend (5173) together and Ctrl-C stops both
- [ ] `make test` runs `npm test` after backend pytest
- [ ] DECISIONS.md entry for CSR-only recorded via the Manager
- [ ] All tests passing
- [ ] No TypeScript errors (`npm run check`)
- [ ] Linting passes (`npm run lint`)
