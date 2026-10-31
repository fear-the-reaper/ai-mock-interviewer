import { PUBLIC_API_URL } from '$app/env/public';
import { apiBase, pageProtocol } from './endpoints';
import { clientLog } from './clientlog';
import { accessToken } from './supabase';

/** Non-2xx response from the backend; `detail` is the backend's `{"detail": "..."}`. */
export class ApiError extends Error {
	constructor(
		public status: number,
		public detail: string,
		/** The parsed JSON error body, for structured errors such as 409 `question_in_use`. */
		public body: unknown = null
	) {
		super(`${status}: ${detail}`);
		this.name = 'ApiError';
	}
}

/** A readable message for a failed call: the backend's detail, or its first validation message
 *  (FastAPI's 422 body is `{detail: [{msg, ...}]}`). */
export function errorText(e: unknown): string {
	if (e instanceof ApiError) {
		const d = (e.body as { detail?: unknown } | null)?.detail;
		if (Array.isArray(d)) {
			const msg = (d[0] as { msg?: unknown } | undefined)?.msg;
			if (typeof msg === 'string') return msg.replace(/^Value error, /, '');
		}
		return e.detail;
	}
	return e instanceof Error ? e.message : String(e);
}

export type TokenSource = () => Promise<string | null>;

/** A path for the log: query names kept, values dropped ("/questions?tag&q"). */
export function logPath(path: string): string {
	const [p, q] = path.split('?', 2);
	if (!q) return p;
	const names = [...new URLSearchParams(q).keys()];
	return `${p}?${[...new Set(names)].join('&')}`;
}

/** Authenticated JSON client for the backend REST API (`/api/...`). */
export function makeApi(baseUrl: string, getToken: TokenSource, fetchFn: typeof fetch = fetch) {
	async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
		const token = await getToken();
		const headers: Record<string, string> = { Accept: 'application/json' };
		if (token) headers['Authorization'] = `Bearer ${token}`;
		if (body !== undefined) headers['Content-Type'] = 'application/json';
		// `[api]` line: method, path (query names only, never values), status, time, error detail
		const what = `${method} /api${logPath(path)}`;
		const started = Date.now();
		let res: Response;
		try {
			res = await fetchFn(`${baseUrl}/api${path}`, {
				method,
				headers,
				body: body === undefined ? undefined : JSON.stringify(body)
			});
		} catch (e) {
			clientLog.log('api', 'error', `${what} failed after ${Date.now() - started}ms: ${String(e)}`);
			throw e;
		}
		const ms = Date.now() - started;
		if (!res.ok) {
			let detail = res.statusText;
			let body: unknown = null;
			try {
				body = await res.json();
				const d = (body as { detail?: unknown })?.detail;
				if (typeof d === 'string') detail = d;
			} catch {
				/* non-JSON error body */
			}
			clientLog.log(
				'api',
				res.status >= 500 ? 'error' : 'warn',
				`${what} ${res.status} ${ms}ms: ${errorText(new ApiError(res.status, detail, body))}`
			);
			throw new ApiError(res.status, detail, body);
		}
		clientLog.log('api', 'info', `${what} ${res.status} ${ms}ms`);
		if (res.status === 204) return undefined as T;
		return (await res.json()) as T;
	}
	return {
		get: <T>(path: string) => request<T>('GET', path),
		post: <T>(path: string, body: unknown) => request<T>('POST', path, body),
		patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body),
		del: <T = void>(path: string) => request<T>('DELETE', path)
	};
}

// '' deployed: calls go to /api on this origin and the edge forwards them (AMI-55)
export const api = makeApi(apiBase(PUBLIC_API_URL, pageProtocol()), accessToken);
