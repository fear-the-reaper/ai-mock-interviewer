// ICE servers for the room's RTCPeerConnection (AMI-54). The backend hands them out at
// `GET /api/rtc/config` (JWT, AMI-53), so TURN credentials can be issued server-side and never
// sit in the bundle. Without an answer the room falls back: no servers when the backend is on
// this machine (host candidates are enough), Google's public STUN otherwise.

export const GOOGLE_STUN: RTCIceServer[] = [{ urls: 'stun:stun.l.google.com:19302' }];

const ICE_URL = /^(stun|stuns|turn|turns):\S+$/;
const asList = (urls: unknown): string[] | null =>
	typeof urls === 'string'
		? [urls]
		: Array.isArray(urls) && urls.length && urls.every((u) => typeof u === 'string')
			? (urls as string[])
			: null;

/**
 * The ICE list in a `/api/rtc/config` body: `{"ice_servers": [{urls, username?, credential?}]}`
 * (`iceServers` and a bare list are accepted too). Null when the body isn't one; a single bad
 * entry rejects the whole list rather than connecting with half of it.
 */
export function parseIceServers(body: unknown): RTCIceServer[] | null {
	const obj = (body ?? {}) as { ice_servers?: unknown; iceServers?: unknown };
	const list = Array.isArray(body) ? body : (obj.ice_servers ?? obj.iceServers);
	if (!Array.isArray(list)) return null;
	const out: RTCIceServer[] = [];
	for (const raw of list) {
		if (!raw || typeof raw !== 'object') return null;
		const { urls, username, credential } = raw as Record<string, unknown>;
		const all = asList(urls);
		if (!all || !all.every((u) => ICE_URL.test(u))) return null;
		if (username !== undefined && typeof username !== 'string') return null;
		if (credential !== undefined && typeof credential !== 'string') return null;
		out.push({
			urls: typeof urls === 'string' ? urls : all,
			...(typeof username === 'string' ? { username } : {}),
			...(typeof credential === 'string' ? { credential } : {})
		});
	}
	return out;
}

/** For the log: each server's scheme and host:port only ("stun stun.l.google.com:19302"). */
export function iceHosts(servers: RTCIceServer[]): string {
	const out = servers.flatMap((s) =>
		(asList(s.urls) ?? []).map((u) => {
			const m = /^(stuns?|turns?):([^?]+)/.exec(u);
			return m ? `${m[1]} ${m[2]}` : 'unrecognised';
		})
	);
	return out.length ? out.join(', ') : 'none';
}

/** For the log: the servers' URLs, never a username or credential. */
export function describeIce(servers: RTCIceServer[]): string {
	if (!servers.length) return 'none';
	return servers
		.map((s) => {
			const urls = (asList(s.urls) ?? []).join(' ');
			return s.credential || s.username ? `${urls} (with credentials)` : urls;
		})
		.join(', ');
}

const reason = (e: unknown): string => {
	if (e instanceof Error && e.message === 'timeout') return 'timed out';
	const status = (e as { status?: unknown } | null)?.status;
	return typeof status === 'number' ? `HTTP ${status}` : 'network error';
};

/**
 * Fetches the ICE list, or falls back. Never rejects, and logs which list the peer gets.
 * `local`: the backend is on this machine (see endpoints.isLoopback).
 */
export async function loadIceServers(
	fetchConfig: () => Promise<unknown>,
	opts: { local: boolean; log: (line: string) => void; timeoutMs?: number }
): Promise<RTCIceServer[]> {
	const fallback = opts.local ? [] : GOOGLE_STUN;
	const using = opts.local ? 'no ICE servers (the backend is on this machine)' : 'Google STUN';
	let timer: ReturnType<typeof setTimeout> | undefined;
	try {
		const body = await Promise.race([
			fetchConfig(),
			new Promise<never>((_, fail) => {
				timer = setTimeout(() => fail(new Error('timeout')), opts.timeoutMs ?? 4000);
			})
		]);
		const servers = parseIceServers(body);
		if (servers) {
			opts.log(`[rtc] ICE servers from the backend: ${describeIce(servers)}`);
			return servers;
		}
		opts.log(`[rtc] ICE config not understood; using ${using}`);
	} catch (e) {
		opts.log(`[rtc] ICE config unavailable (${reason(e)}); using ${using}`);
	} finally {
		clearTimeout(timer);
	}
	return fallback;
}
