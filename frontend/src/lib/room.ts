// Pure state for the interview room: a reducer over server events plus the debug-log helpers.
// Keeping this out of the component makes the page's behaviour unit-testable without a browser.

import type { Level } from './clientlog';
import { CLOSE_BUSY, CLOSE_CONNECT_TIMEOUT } from './ws';
import type { EndStatus, InterviewerState, SayKind, ServerEvent, Stage } from './ws';

export type RoomPhase = 'idle' | 'starting' | 'connecting' | 'live' | 'ended';

export interface RoomState {
	phase: RoomPhase;
	status: EndStatus | null;
	/** Current interview stage; null until the server sends one (banks without an intro). */
	stage: Stage | null;
	interviewer: InterviewerState | null;
	say: string;
	sayKind: SayKind | null;
	/** The big line on screen: the latest question, follow-up or clarification (see `takesLine`). */
	line: string;
	lineKind: SayKind | null;
	position: number;
	total: number;
	secondsLeft: number | null;
	logFile: string | null;
	timings: Record<string, unknown> | null;
	log: string[];
	error: string | null;
	/** True from the first End click until `ended` arrives; the End button stays disabled. */
	ending: boolean;
	/** Why the socket closed early: the server said so (close 4422 → name_required, 4429 →
	 *  busy, AMI-58), or it never opened (unreachable, AMI-55). */
	closeReason: 'name_required' | 'unreachable' | 'busy' | null;
	/** Epoch ms when the candidate joined (the elapsed timer), null before Join. */
	joinedAt: number | null;
}

export const LOG_LIMIT = 600;
export const SILENCE_RMS = 0.002;
export const SILENCE_MS = 5000;

export const initialRoom = (): RoomState => ({
	phase: 'idle',
	status: null,
	stage: null,
	interviewer: null,
	say: '',
	sayKind: null,
	line: '',
	lineKind: null,
	position: 0,
	total: 0,
	secondsLeft: null,
	logFile: null,
	timings: null,
	log: [],
	error: null,
	ending: false,
	closeReason: null,
	joinedAt: null
});

/** Where the room's log lines also go: the page's client log (AMI-56), set by the room. */
let sink: ((line: string, level?: Level) => void) | null = null;
export function setLogSink(fn: ((line: string, level?: Level) => void) | null): void {
	sink = fn;
}

export function withLog(s: RoomState, line: string, level?: Level): RoomState {
	sink?.(line, level);
	const log = s.log.length >= LOG_LIMIT ? s.log.slice(s.log.length - LOG_LIMIT + 1) : s.log;
	return { ...s, log: [...log, line] };
}

export function reduceRoom(s: RoomState, e: ServerEvent): RoomState {
	switch (e.event) {
		case 'answer':
			return withLog({ ...s, phase: 'live' }, '[rtc] answer received');
		case 'ice':
			return s;
		case 'state':
			return withLog(
				{
					...s,
					interviewer: e.state,
					secondsLeft: e.state === 'saying' ? null : s.secondsLeft
				},
				`[state] ${s.interviewer ?? '-'}→${e.state}`
			);
		case 'stage':
			return withLog({ ...s, stage: e.stage }, '[stage] ' + (s.stage ?? '-') + '→' + e.stage);
		case 'say': {
			const line = takesLine(s, e.kind) ? { line: e.text, lineKind: e.kind } : {};
			return withLog(
				{ ...s, say: e.text, sayKind: e.kind, ...line },
				`[say] ${e.kind}${e.redelivered ? ' (re-delivered)' : ''}: "${e.text}"`
			);
		}
		case 'progress':
			return withLog(
				{ ...s, position: e.position, total: e.total },
				`[event] progress ${e.position}/${e.total}`
			);
		case 'inactivity_warning':
			return withLog(
				{ ...s, secondsLeft: Math.max(0, Math.round(e.seconds_left)) },
				`[event] inactivity_warning ${e.seconds_left.toFixed(1)}s left`
			);
		case 'interrupted':
			return withLog(s, '[event] interrupted (server dropped unplayed audio)');
		case 'timings':
			return withLog({ ...s, timings: e.summary }, '[timings] ' + formatTimings(e.summary));
		case 'log_file':
			return withLog({ ...s, logFile: e.path }, '[log] this interview is logged to ' + e.path);
		case 'report':
			return withLog(s, '[report] received');
		case 'ended':
			return withLog(
				{ ...s, phase: 'ended', status: e.status, secondsLeft: null, ending: false },
				'[event] ended ' + e.status
			);
	}
}

const OPENING_KINDS: ReadonlySet<string> = new Set(['opening', 'greeting', 'intro']);
const QUESTION_KINDS: ReadonlySet<string> = new Set(['question', 'follow_up', 'clarify']);
const CLOSING_KINDS: ReadonlySet<string> = new Set(['closing', 'feedback']);

/**
 * Which interviewer lines become the big line on screen ("question first", docs/design/redesign.md):
 * - a question, follow-up or clarification always does: a follow-up is a new question and
 *   replaces the one shown, never a sub-label;
 * - the opening does until a later question replaces it: it ends with question 1, and the owner
 *   wants the whole opening held through listening and thinking (BUGS.md #17), never question 1
 *   alone and never the intro again once a question has replaced it;
 * - the closing and the spoken feedback do, because no question is open any more;
 * - nudges ("take your time") and empty lines never do.
 */
export function takesLine(s: RoomState, kind: SayKind): boolean {
	if (QUESTION_KINDS.has(kind) || CLOSING_KINDS.has(kind)) return true;
	if (OPENING_KINDS.has(kind)) return s.lineKind === null || OPENING_KINDS.has(s.lineKind);
	return false;
}

/** The text shown in the question slot; while the analysis runs before the spoken feedback, the
 *  slot says so. A re-delivered line with the same text leaves it unchanged (no fade). */
export function displayLine(s: RoomState): string {
	if (preparingFeedback(s)) return 'Preparing your feedback…';
	return s.line;
}

/** After the closing line, while grading and the analysis finish before the spoken feedback. */
export function preparingFeedback(s: RoomState): boolean {
	return s.phase !== 'ended' && s.stage === 'feedback' && s.interviewer === 'thinking';
}

/** The word after "Maya ·". */
export function stateWord(s: RoomState): 'speaking' | 'listening' | 'thinking' | 'joining' {
	if (s.interviewer === 'saying') return 'speaking';
	if (s.interviewer === 'listening') return 'listening';
	if (s.interviewer === 'thinking') return 'thinking';
	return 'joining';
}

/** The listening hint and your mic level on the self-view: Maya is waiting for your answer. */
export function listening(s: RoomState): boolean {
	return s.phase === 'live' && s.interviewer === 'listening' && s.stage !== 'feedback' && !s.ending;
}

/** "4:07", or "1:02:09" past an hour. */
export function fmtElapsed(ms: number): string {
	const total = Math.max(0, Math.floor(ms / 1000));
	const h = Math.floor(total / 3600);
	const m = Math.floor((total % 3600) / 60);
	const sec = String(total % 60).padStart(2, '0');
	return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}

/** A leading title before a capitalised name ("Dr. Helen Okafor"): part of the name, and its
 *  full stop is not the end of a sentence (BUGS.md #18). */
const TITLE = /^(?:Dr|Prof|Mr|Mrs|Ms|Mx)\.?\s+(?=\p{Lu})/u;
const BARE_TITLE = /^(?:Dr|Prof|Mr|Mrs|Ms|Mx)$/;

/** The persona's name when it opens with one ("Maya, a warm…" → "Maya", "Dr. Daniel Reyes,
 *  associate…" → "Dr. Daniel Reyes"), else null. */
export function personaName(persona: string | null | undefined): string | null {
	const text = (persona ?? '').trim();
	const title = TITLE.exec(text)?.[0] ?? '';
	const head =
		text
			.slice(title.length)
			.split(/[,.;:(—–-]/, 1)[0]
			?.trim() ?? '';
	if (!head || head.length > 32 || (!title && BARE_TITLE.test(head))) return null;
	const words = head.split(/\s+/);
	if (words.length > 3) return null;
	if (!words.every((w) => /^\p{Lu}[\p{L}'’]*$/u.test(w))) return null;
	return title ? `${title.trim()} ${head}` : head;
}

/** The avatar letter: the name's first letter after any title ("Dr. Helen Okafor" → "H"). */
export function personaInitial(name: string): string {
	return name.trim().replace(TITLE, '').charAt(0).toUpperCase();
}

/** The persona's first sentence ("Maya, hiring manager"), for one-line mentions; a leading
 *  title's full stop does not end it. */
export function personaLead(persona: string | null | undefined): string {
	const text = (persona ?? '').trim();
	const title = TITLE.exec(text)?.[0] ?? '';
	const first = text.slice(title.length).split(/(?<=\.)\s/, 1)[0] ?? '';
	return (title + first.replace(/\.$/, '')).trim();
}

/** The End button: the first request sends one `end` frame; later clicks send nothing until
 *  `ended` arrives (the owner once clicked it ~22 times while the server finished up). */
export function requestEnd(s: RoomState): { state: RoomState; send: boolean } {
	if (s.ending || s.phase === 'ended' || (s.phase !== 'live' && s.phase !== 'connecting')) {
		return { state: s, send: false };
	}
	return { state: withLog({ ...s, ending: true }, '[sent] end'), send: true };
}

/**
 * The socket closed, or gave up, before it ever opened: nothing reached the interview server
 * (BUGS.md #20). The room says so instead of waiting on "joining…"; the log keeps the code.
 */
export function connectFailed(s: RoomState, code: number): RoomState {
	if (s.phase === 'ended') return s;
	const why = code === CLOSE_CONNECT_TIMEOUT ? `${code}, no answer in 15 s` : String(code);
	return withLog(
		{ ...s, phase: 'ended', status: 'ABORTED', secondsLeft: null, closeReason: 'unreachable' },
		`[ws] could not connect to the interview server (close ${why})`
	);
}

/** A dropped socket before `ended` counts as ABORTED (overview: no resume). */
export const CLOSE_NAME_REQUIRED = 4422;

export function socketClosed(s: RoomState, code: number): RoomState {
	if (s.phase === 'ended') return s;
	if (code === CLOSE_NAME_REQUIRED) {
		return withLog(
			{ ...s, phase: 'ended', status: 'ABORTED', secondsLeft: null, closeReason: 'name_required' },
			`[ws] closed (${code}): name required`
		);
	}
	if (code === CLOSE_BUSY) {
		// not an error: nothing started on the server and the session stays IN_PROGRESS, so no
		// status is set here and Try again rejoins with the same session id
		return withLog(
			{ ...s, phase: 'ended', status: null, secondsLeft: null, ending: false, closeReason: 'busy' },
			`[ws] closed (${code}): interviewer busy`,
			'info'
		);
	}
	return withLog(
		{ ...s, phase: 'ended', status: 'ABORTED', secondsLeft: null },
		`[ws] closed (${code}) before the interview ended`
	);
}

type Stat = { avg?: number; median?: number; p90?: number; max?: number; n?: number } | undefined;
const stat = (x: unknown): string => {
	const v = x as Stat;
	return v && v.n
		? `avg=${v.avg}ms median=${v.median}ms p90=${v.p90}ms max=${v.max}ms n=${v.n}`
		: 'n=0';
};

export function formatTimings(t: Record<string, unknown>): string {
	const lines = [
		`decisions=${t.decisions ?? '-'} turns=${t.turns ?? '-'} wall=${t.wall_ms ?? '-'}ms`,
		`you waited (Check ∥ Flow): ${stat(t.brain_wait_ms)}`,
		`check: ${stat(t.check_ms)}   flow: ${stat(t.flow_ms)}`,
		`grade: ${stat(t.grade_ms)}   analysis: ${t.analysis_ms ?? '-'}ms`,
		`response→first audio: ${stat(t.response_to_audio_ms)}`,
		`off_script=${t.off_script_turns ?? 0} redeliveries=${t.redeliveries ?? 0} fidelity avg=${t.fidelity_avg ?? '-'}`
	];
	return lines.join('\n');
}

/** Per-second mic lines, matching the backend's wording so both sides line up by eye. */
export function micLines(sample: { rms: number; frames: number; bytes: number }): string[] {
	return [
		`[audio] received user audio: 50 frames, rms=${sample.rms.toFixed(3)}`,
		`[audio] sending user audio: ${sample.frames} frames, ${sample.bytes} bytes`
	];
}

export interface SilenceTracker {
	since: number | null;
}

/** Returns a warning line when the mic has stayed under the RMS floor for SILENCE_MS. */
export function trackSilence(t: SilenceTracker, rms: number, now: number): string | null {
	if (rms >= SILENCE_RMS) {
		t.since = null;
		return null;
	}
	if (t.since === null) {
		t.since = now;
		return null;
	}
	if (now - t.since >= SILENCE_MS) {
		t.since = now;
		return '[mic] silent (rms < 0.002 for 5 s; is the mic muted?)';
	}
	return null;
}
