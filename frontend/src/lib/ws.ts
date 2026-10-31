// Typed client for the interview WebSocket (signaling + JSON events). Audio travels on the
// RTCPeerConnection (see rtc.ts); this socket never carries binary frames.
//
// Protocol: IMPLEMENTATION_PLAN.md › Shared Contracts › WebSocket protocol. The `auth` frame is
// sent first when a token is given (the authenticated `/ws/call` route); the dev route `/ws/dev`
// needs none, so pass `token: null` there. No reconnect: a dropped socket ends the interview.

export type InterviewerState = 'listening' | 'thinking' | 'saying';
export type SayKind =
	| 'greeting'
	| 'opening'
	| 'intro'
	| 'question'
	| 'follow_up'
	| 'clarify'
	| 'nudge'
	| 'closing'
	| 'feedback'
	| 'empty';
/** Interview stage (docs/interview-stages.md): intro, the bank's questions, spoken feedback. */
export type Stage = 'intro' | 'questions' | 'feedback';
export type EndStatus = 'COMPLETE' | 'CANCELLED' | 'ABORTED' | 'FAILED';

export type ServerEvent =
	| { event: 'answer'; sdp: string }
	| { event: 'ice'; candidate: RTCIceCandidateInit }
	| { event: 'state'; state: InterviewerState }
	| { event: 'stage'; stage: Stage }
	| { event: 'say'; text: string; kind: SayKind; redelivered: boolean }
	| { event: 'progress'; position: number; total: number }
	| { event: 'inactivity_warning'; seconds_left: number }
	| { event: 'interrupted' }
	| { event: 'timings'; summary: Record<string, unknown> }
	| { event: 'log_file'; path: string }
	| { event: 'report'; report: unknown }
	| { event: 'ended'; status: EndStatus };

export type ClientEvent =
	// `session_id` is the v3 name (docs/wave10-product.md §2); `interview_id` is sent as the
	// alias the backend accepts for one release.
	| { event: 'auth'; session_id: string; interview_id: string; token: string }
	| { event: 'offer'; sdp: string }
	| { event: 'ice'; candidate: RTCIceCandidateInit }
	| { event: 'end' }
	// keep-alive (AMI-55): Cloudflare closes a WebSocket after ~100 s without traffic
	| { event: 'ping' };

const INTERVIEWER_STATES: readonly string[] = ['listening', 'thinking', 'saying'];
const SAY_KINDS: readonly string[] = [
	'greeting',
	'opening',
	'intro',
	'question',
	'follow_up',
	'clarify',
	'nudge',
	'closing',
	'feedback',
	'empty'
];
const STAGES: readonly string[] = ['intro', 'questions', 'feedback'];
const END_STATUSES: readonly string[] = ['COMPLETE', 'CANCELLED', 'ABORTED', 'FAILED'];

/** Validates one raw frame into a `ServerEvent`; returns null for unknown or malformed ones. */
export function parseServerEvent(raw: unknown): ServerEvent | null {
	if (!raw || typeof raw !== 'object') return null;
	const r = raw as Record<string, unknown>;
	switch (r.event) {
		case 'answer':
			return typeof r.sdp === 'string' ? { event: 'answer', sdp: r.sdp } : null;
		case 'ice':
			return r.candidate && typeof r.candidate === 'object'
				? { event: 'ice', candidate: r.candidate as RTCIceCandidateInit }
				: null;
		case 'state':
			return typeof r.state === 'string' && INTERVIEWER_STATES.includes(r.state)
				? { event: 'state', state: r.state as InterviewerState }
				: null;
		case 'stage':
			return typeof r.stage === 'string' && STAGES.includes(r.stage)
				? { event: 'stage', stage: r.stage as Stage }
				: null;
		case 'say':
			return typeof r.text === 'string'
				? {
						event: 'say',
						text: r.text,
						kind: (typeof r.kind === 'string' && SAY_KINDS.includes(r.kind)
							? r.kind
							: 'question') as SayKind,
						redelivered: r.redelivered === true
					}
				: null;
		case 'progress':
			return typeof r.position === 'number' && typeof r.total === 'number'
				? { event: 'progress', position: r.position, total: r.total }
				: null;
		case 'inactivity_warning':
			return typeof r.seconds_left === 'number'
				? { event: 'inactivity_warning', seconds_left: r.seconds_left }
				: null;
		case 'interrupted':
			return { event: 'interrupted' };
		case 'timings': {
			const { event: _event, ...summary } = r;
			void _event;
			return { event: 'timings', summary };
		}
		case 'log_file':
			return typeof r.path === 'string' ? { event: 'log_file', path: r.path } : null;
		case 'report':
			return { event: 'report', report: r.report };
		case 'ended':
			return typeof r.status === 'string' && END_STATUSES.includes(r.status)
				? { event: 'ended', status: r.status as EndStatus }
				: null;
		default:
			return null;
	}
}

export interface CallSocketHandlers {
	/** Socket open and (if a token was given) the auth frame sent. Send the offer from here. */
	onOpen: () => void;
	onEvent: (e: ServerEvent) => void;
	/** A frame that did not parse as a known event; logged, never acted on. */
	onUnknown?: (raw: unknown) => void;
	onClose: (code: number, reason: string) => void;
	onError?: () => void;
}

export type SocketFactory = (url: string) => WebSocket;

export interface CallSocketOptions {
	url: string;
	/** The session (one attempt) this room belongs to. */
	sessionId: string;
	/** Supabase access token for `/ws/call`; null for the dev route. */
	token: string | null;
	handlers: CallSocketHandlers;
	factory?: SocketFactory;
	/** Ping interval while open; KEEPALIVE_MS by default. */
	keepaliveMs?: number;
	/** How long the socket may stay connecting before the room gives up; CONNECT_TIMEOUT_MS. */
	connectTimeoutMs?: number;
}

/** A `ping` every 25 s keeps the call socket alive through Cloudflare's ~100 s idle limit. */
export const KEEPALIVE_MS = 25_000;
/** A socket that hasn't opened by then never will (BUGS.md #20: it can hang in CONNECTING). */
export const CONNECT_TIMEOUT_MS = 15_000;
/** The close code reported when the socket gave up connecting (mirrors HTTP 408). */
export const CLOSE_CONNECT_TIMEOUT = 4408;

export class CallSocket {
	private readonly ws: WebSocket;
	private closedByUs = false;
	private finished = false;
	private keepalive: ReturnType<typeof setInterval> | null = null;
	private connecting: ReturnType<typeof setTimeout> | null = null;

	constructor(private readonly opts: CallSocketOptions) {
		const factory = opts.factory ?? ((u) => new WebSocket(u));
		this.ws = factory(opts.url);
		this.connecting = setTimeout(() => this.giveUp(), opts.connectTimeoutMs ?? CONNECT_TIMEOUT_MS);
		this.ws.onopen = () => {
			this.stopConnecting();
			this.keepalive = setInterval(
				() => this.send({ event: 'ping' }),
				opts.keepaliveMs ?? KEEPALIVE_MS
			);
			if (opts.token) {
				this.send({
					event: 'auth',
					session_id: opts.sessionId,
					interview_id: opts.sessionId,
					token: opts.token
				});
			}
			opts.handlers.onOpen();
		};
		this.ws.onmessage = (m: MessageEvent) => {
			if (typeof m.data !== 'string') return; // never expected; audio is on WebRTC
			let raw: unknown;
			try {
				raw = JSON.parse(m.data);
			} catch {
				opts.handlers.onUnknown?.(m.data);
				return;
			}
			const ev = parseServerEvent(raw);
			if (ev) opts.handlers.onEvent(ev);
			else opts.handlers.onUnknown?.(raw);
		};
		this.ws.onclose = (e: CloseEvent) => this.finish(e.code, e.reason);
		this.ws.onerror = () => opts.handlers.onError?.();
	}

	get isOpen(): boolean {
		return this.ws.readyState === 1;
	}

	send(ev: ClientEvent): boolean {
		if (!this.isOpen) return false;
		this.ws.send(JSON.stringify(ev));
		return true;
	}

	/** The user ends the interview; the server answers with `ended` and closes. */
	end(): boolean {
		return this.send({ event: 'end' });
	}

	close(): void {
		this.stopTimers();
		if (this.closedByUs) return;
		this.closedByUs = true;
		if (this.ws.readyState === 0 || this.ws.readyState === 1) this.ws.close(1000, 'client');
	}

	private stopConnecting(): void {
		if (this.connecting) clearTimeout(this.connecting);
		this.connecting = null;
	}

	private stopTimers(): void {
		this.stopConnecting();
		if (this.keepalive) clearInterval(this.keepalive);
		this.keepalive = null;
	}

	/** onClose fires once, whether the browser closed the socket or we gave up on it. */
	private finish(code: number, reason: string): void {
		this.stopTimers();
		if (this.finished) return;
		this.finished = true;
		this.opts.handlers.onClose(code, reason);
	}

	private giveUp(): void {
		if (this.ws.readyState !== 0) return;
		try {
			this.ws.close();
		} catch {
			/* still report it below */
		}
		this.finish(CLOSE_CONNECT_TIMEOUT, 'connect timeout');
	}
}

/** Resolves the socket URL for an interview from the configured base. */
export function socketUrl(base: string): string {
	return base.replace(/^http/, 'ws');
}
