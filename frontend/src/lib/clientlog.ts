// The browser's verbose log (AMI-56): every page, above all the interview room, keeps timestamped
// `[area]` lines like the backend's actors, mirrors them to the console, and ships them to
// `POST /api/client-logs` over HTTPS (never the WebSocket: the failures that matter happen before
// it opens). The backend stores them beside the interview's own log. Pinned contract:
// IMPLEMENTATION_PLAN.md › Shared Contracts › `POST /api/client-logs`.
//
// Never logs tokens, passwords, emails, transcripts or full SDP; every message is redacted here
// and again on the server.
import { PUBLIC_API_URL } from '$app/env/public';
import { apiBase, pageProtocol } from './endpoints';

export type Level = 'debug' | 'info' | 'warn' | 'error';
export interface LogLine {
	t: string;
	ms: number;
	area: string;
	level: Level;
	msg: string;
}

/** The buffer keeps at most this much unsent; the oldest lines go first (and are counted). */
export const BUFFER_MAX_LINES = 2000;
export const BUFFER_MAX_BYTES = 256 * 1024;
/** The regular flush. A warning or error flushes early, at most once per URGENT_GAP_MS. */
export const FLUSH_MS = 10_000;
export const URGENT_GAP_MS = 5_000;
const MSG_MAX = 2000;
const HISTORY_MAX = 600;
/** Per request, under the server's limits (500 lines and 128 KB signed in; 100 and 32 KB not). */
const BATCH = {
	signedIn: { lines: 500, bytes: 120 * 1024 },
	anonymous: { lines: 100, bytes: 30 * 1024 }
};
/** Browsers cap a beacon (and a keepalive fetch) at 64 KB. */
const BEACON_BYTES = 60 * 1024;
const MAX_BACKOFF_MS = 5 * 60_000;

const REDACTIONS: [RegExp, string][] = [
	[/\bBearer\s+[A-Za-z0-9._~+/=-]+/gi, 'Bearer [redacted]'],
	[/\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*/g, '[redacted]'],
	[/\bsb_(?:secret|publishable)_[A-Za-z0-9_-]+/g, '[redacted]'],
	[/\b(access_token|refresh_token|token|password|apikey|api_key)=[^&\s"'#]+/gi, '$1=[redacted]'],
	[/"(access_token|refresh_token|token|password|apikey)"\s*:\s*"[^"]*"/gi, '"$1":"[redacted]"'],
	[/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, '[email]'],
	[/(^|\n)v=0\r?\n[\s\S]*/g, '$1[sdp]']
];

/** Tokens, passwords, emails and SDP out of a message; the server repeats this. */
export function redact(msg: string): string {
	let out = msg;
	for (const [pattern, replacement] of REDACTIONS) out = out.replace(pattern, replacement);
	return out;
}

/** "Text that could go on…" cut to `max` characters, for lines that quote what's on screen. */
export const clip = (text: string, max = 80): string =>
	text.length > max ? text.slice(0, max - 1) + '…' : text;

const AREA = /^[a-z0-9_-]{1,16}$/;
const sizeOf = (l: LogLine) => JSON.stringify(l).length + 1;

/** Where the room's own `[tag] …` lines belong (room.ts and MeetingRoom log them that way). */
export function routeLine(text: string): { area: string; msg: string; level: Level } {
	const m = /^\[([A-Za-z0-9_-]{1,16})\]\s?([\s\S]*)$/.exec(text);
	if (!m) return { area: 'room', msg: text, level: 'info' };
	const tag = m[1].toLowerCase();
	const rest = m[2];
	switch (tag) {
		case 'say': {
			// the interviewer's line, clipped: the screen shows it; the log only needs to identify it
			const q = /^([^:]*):\s"([\s\S]*)"$/.exec(rest);
			return {
				area: 'room',
				msg: q ? `say ${q[1]}: "${clip(q[2])}"` : `say ${rest}`,
				level: 'info'
			};
		}
		case 'state':
		case 'stage':
		case 'event':
		case 'sent':
		case 'timings':
		case 'log':
		case 'report':
			return { area: 'room', msg: `${tag} ${clip(rest, 600)}`, level: 'info' };
		case 'error':
			return { area: 'room', msg: rest, level: 'error' };
		case 'audio':
			return { area: 'media', msg: `audio ${rest}`, level: 'debug' };
		case 'mic':
		case 'camera':
			return {
				area: 'media',
				msg: `${tag} ${rest}`,
				level: /silent|unavailable|error|blocked|denied/i.test(rest) ? 'warn' : 'info'
			};
		default:
			return {
				area: AREA.test(tag) ? tag : 'room',
				msg: rest,
				level: /could not connect|failed/i.test(rest)
					? 'error'
					: /\berror\b|closed \(/i.test(rest)
						? 'warn'
						: 'info'
			};
	}
}

export interface SendResult {
	status: number;
	/** Seconds, from `Retry-After` on a 429. */
	retryAfter: number | null;
}
export interface Transport {
	/** A regular flush: JSON with the token in `Authorization`. */
	post(url: string, body: string, token: string | null): Promise<SendResult>;
	/** The page is going away: `navigator.sendBeacon`; false when the browser refused it. */
	beacon(url: string, body: string): boolean;
	/** The beacon's fallback: `fetch` with `keepalive`, fire and forget. */
	keepalive(url: string, body: string): void;
}

export interface ClientLogDeps {
	url: () => string;
	transport: Transport;
	now?: () => number;
	sinceLoad?: () => number;
	/** Echo every line to the console (off under Vitest). */
	mirror?: boolean;
	pageId?: string;
}

const randomId = () => {
	const bytes = new Uint8Array(9);
	globalThis.crypto?.getRandomValues?.(bytes);
	return Array.from(
		bytes,
		(b) => 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_'[b & 63]
	).join('');
};

export class ClientLog {
	pageId: string;
	private pending: LogLine[] = [];
	private pendingBytes = 0;
	private dropped = 0;
	private history: LogLine[] = [];
	private listeners = new Set<() => void>();
	private token: string | null = null;
	private session: string | null = null;
	private route = '/';
	private timer: ReturnType<typeof setInterval> | null = null;
	private urgent: ReturnType<typeof setTimeout> | null = null;
	private lastFlush = 0;
	private blockedUntil = 0;
	private failures = 0;
	private inflight = false;
	private readonly now: () => number;
	private readonly sinceLoad: () => number;

	constructor(private readonly deps: ClientLogDeps) {
		this.pageId = deps.pageId ?? randomId();
		this.now = deps.now ?? Date.now;
		this.sinceLoad = deps.sinceLoad ?? (() => globalThis.performance?.now() ?? 0);
	}

	/** The signed-in user's JWT: sent with every flush, never logged. */
	setToken(token: string | null): void {
		this.token = token;
	}

	/** The interview session this page belongs to, so the server files the lines beside it. */
	setSession(id: string | null): void {
		this.session = id;
	}

	setRoute(path: string): void {
		this.route = path.split(/[?#]/)[0].slice(0, 200) || '/';
	}

	log(area: string, level: Level, msg: string): void {
		const line: LogLine = {
			t: new Date(this.now()).toISOString(),
			ms: Math.round(this.sinceLoad()),
			area: AREA.test(area) ? area : 'page',
			level,
			msg: redact(msg).slice(0, MSG_MAX)
		};
		this.pending.push(line);
		this.pendingBytes += sizeOf(line);
		while (this.pending.length > BUFFER_MAX_LINES || this.pendingBytes > BUFFER_MAX_BYTES) {
			const old = this.pending.shift();
			if (!old) break;
			this.pendingBytes -= sizeOf(old);
			this.dropped++;
		}
		this.history.push(line);
		if (this.history.length > HISTORY_MAX) this.history.shift();
		if (this.deps.mirror) {
			const out = level === 'debug' ? console.debug : console[level];
			out(`[${line.area}] ${line.msg}`);
		}
		for (const fn of this.listeners) fn();
		if (level === 'warn' || level === 'error') this.soon();
	}

	/** A room line, `[tag] message`, filed under its area (routeLine); `level` overrides. */
	line(text: string, level?: Level): void {
		const r = routeLine(text);
		this.log(r.area, level ?? r.level, r.msg);
	}

	/** The recent lines, for the room's `?debug=1` panel. */
	recent(): LogLine[] {
		return this.history.slice();
	}

	subscribe(fn: () => void): () => void {
		this.listeners.add(fn);
		return () => this.listeners.delete(fn);
	}

	get unsent(): number {
		return this.pending.length;
	}

	/** The session the next flush is filed under. */
	get sessionId(): string | null {
		return this.session;
	}

	start(): void {
		if (this.timer) return;
		this.timer = setInterval(() => void this.flush(), FLUSH_MS);
	}

	stop(): void {
		if (this.timer) clearInterval(this.timer);
		if (this.urgent) clearTimeout(this.urgent);
		this.timer = null;
		this.urgent = null;
	}

	/** Sends the next batch. Kept on a network error or 5xx (with backoff) and on a 429 (until
	 *  `Retry-After`); dropped on 413 or 422, which no retry would fix. */
	async flush(): Promise<void> {
		if (!this.timer) return; // nothing leaves before start()
		if (this.inflight || !this.pending.length || this.now() < this.blockedUntil) return;
		this.inflight = true;
		this.lastFlush = this.now();
		const batch = this.take(this.token ? BATCH.signedIn : BATCH.anonymous);
		try {
			const res = await this.deps.transport.post(
				this.deps.url(),
				this.body(batch, false),
				this.token
			);
			if (res.status >= 200 && res.status < 300) {
				this.failures = 0;
			} else if (res.status === 429) {
				this.requeue(batch);
				this.blockedUntil = this.now() + (res.retryAfter ?? 60) * 1000;
			} else if (res.status === 413 || res.status === 422) {
				if (this.deps.mirror) console.warn(`[clientlog] batch refused (${res.status}); dropped`);
			} else {
				this.requeue(batch);
				this.backoff();
			}
		} catch {
			this.requeue(batch);
			this.backoff();
		} finally {
			this.inflight = false;
		}
	}

	/** The page is being hidden or unloaded: a beacon (token in the body, since a beacon can't set
	 *  headers), else a keepalive fetch. */
	flushOnHide(): void {
		if (!this.timer || !this.pending.length) return;
		const limits = this.token ? BATCH.signedIn : BATCH.anonymous;
		const batch = this.take({ lines: limits.lines, bytes: Math.min(limits.bytes, BEACON_BYTES) });
		const body = this.body(batch, true);
		const url = this.deps.url();
		if (!this.deps.transport.beacon(url, body)) this.deps.transport.keepalive(url, body);
	}

	/** For tests. */
	reset(): void {
		this.stop();
		this.pending = [];
		this.pendingBytes = 0;
		this.dropped = 0;
		this.history = [];
		this.token = null;
		this.session = null;
		this.route = '/';
		this.lastFlush = 0;
		this.blockedUntil = 0;
		this.failures = 0;
		this.inflight = false;
		for (const fn of this.listeners) fn();
	}

	private soon(): void {
		if (!this.timer || this.urgent) return;
		const wait = Math.max(200, this.lastFlush + URGENT_GAP_MS - this.now());
		this.urgent = setTimeout(() => {
			this.urgent = null;
			void this.flush();
		}, wait);
	}

	private backoff(): void {
		this.failures++;
		this.blockedUntil = this.now() + Math.min(MAX_BACKOFF_MS, FLUSH_MS * 2 ** (this.failures - 1));
	}

	private take(limit: { lines: number; bytes: number }): LogLine[] {
		const out: LogLine[] = [];
		let bytes = 0;
		if (this.dropped) {
			const note: LogLine = {
				t: new Date(this.now()).toISOString(),
				ms: Math.round(this.sinceLoad()),
				area: 'page',
				level: 'warn',
				msg: `dropped ${this.dropped} lines: the log buffer was full`
			};
			out.push(note);
			bytes += sizeOf(note);
			this.dropped = 0;
		}
		while (this.pending.length && out.length < limit.lines) {
			const size = sizeOf(this.pending[0]);
			if (out.length && bytes + size > limit.bytes) break;
			const line = this.pending.shift() as LogLine;
			this.pendingBytes -= size;
			bytes += size;
			out.push(line);
		}
		return out;
	}

	private requeue(batch: LogLine[]): void {
		this.pending = batch.concat(this.pending);
		this.pendingBytes = this.pending.reduce((n, l) => n + sizeOf(l), 0);
		while (this.pending.length > BUFFER_MAX_LINES || this.pendingBytes > BUFFER_MAX_BYTES) {
			const old = this.pending.shift() as LogLine;
			this.pendingBytes -= sizeOf(old);
			this.dropped++;
		}
	}

	private body(lines: LogLine[], withToken: boolean): string {
		return JSON.stringify({
			page_id: this.pageId,
			...(this.session ? { session_id: this.session } : {}),
			route: this.route,
			...(withToken && this.token ? { token: this.token } : {}),
			lines
		});
	}
}

const browserTransport: Transport = {
	async post(url, body, token) {
		const headers: Record<string, string> = { 'content-type': 'application/json' };
		if (token) headers.authorization = `Bearer ${token}`;
		const res = await fetch(url, { method: 'POST', headers, body });
		const retry = Number(res.headers.get('retry-after'));
		return { status: res.status, retryAfter: Number.isFinite(retry) && retry > 0 ? retry : null };
	},
	beacon(url, body) {
		return typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function'
			? navigator.sendBeacon(url, body)
			: false;
	},
	keepalive(url, body) {
		void fetch(url, {
			method: 'POST',
			body,
			keepalive: true,
			headers: { 'content-type': 'text/plain' }
		}).catch(() => {});
	}
};

/** The page's log. Lines are kept from the start; nothing is sent until startClientLog(). */
export const clientLog = new ClientLog({
	url: () => `${apiBase(PUBLIC_API_URL, pageProtocol())}/api/client-logs`,
	transport: browserTransport,
	mirror: !globalThis.process?.env?.VITEST
});

const errorText = (e: unknown): string =>
	e instanceof Error ? `${e.name}: ${e.message}${e.stack ? '\n' + e.stack : ''}` : String(e);

/** Starts the regular flush and the page-level `[page]` lines and listeners; returns a stop. */
export function startClientLog(log: ClientLog = clientLog): () => void {
	if (typeof window === 'undefined') return () => {};
	log.setRoute(location.pathname);
	const nav = navigator as Navigator & { userAgentData?: { platform?: string } };
	log.log('page', 'info', `load ${location.origin}${location.pathname}, page ${log.pageId}`);
	log.log('page', 'info', `user agent ${nav.userAgent}`);
	log.log(
		'page',
		'info',
		`platform ${nav.userAgentData?.platform || nav.platform || 'unknown'}, screen ${screen.width}x${screen.height}@${devicePixelRatio}, viewport ${innerWidth}x${innerHeight}, language ${nav.language}, ${nav.onLine ? 'online' : 'offline'}`
	);
	const onError = (e: ErrorEvent) =>
		log.log(
			'page',
			'error',
			`uncaught ${e.error ? errorText(e.error) : e.message} at ${e.filename}:${e.lineno}:${e.colno}`
		);
	const onRejection = (e: PromiseRejectionEvent) =>
		log.log('page', 'error', `unhandled rejection ${errorText(e.reason)}`);
	const onOnline = () => log.log('page', 'info', 'online');
	const onOffline = () => log.log('page', 'warn', 'offline');
	const onHide = () => log.flushOnHide();
	const onVisibility = () => {
		log.log('page', 'debug', `visibility ${document.visibilityState}`);
		if (document.visibilityState === 'hidden') log.flushOnHide();
	};
	addEventListener('error', onError);
	addEventListener('unhandledrejection', onRejection);
	addEventListener('online', onOnline);
	addEventListener('offline', onOffline);
	addEventListener('pagehide', onHide);
	document.addEventListener('visibilitychange', onVisibility);
	log.start();
	return () => {
		removeEventListener('error', onError);
		removeEventListener('unhandledrejection', onRejection);
		removeEventListener('online', onOnline);
		removeEventListener('offline', onOffline);
		removeEventListener('pagehide', onHide);
		document.removeEventListener('visibilitychange', onVisibility);
		log.stop();
	};
}
