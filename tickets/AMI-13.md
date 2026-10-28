Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-13: Room page: WS client, interrupted flush, playback_done, counter, banner, End (5 pts, blocked by: AMI-12)

**Agent:** frontend-developer · **Wave:** 3 · **Owns:** `frontend/` only. Builds against the pinned WebSocket protocol using the stub server below, so it does not wait for AMI-11.

> **Amended by AMI-23 (WebRTC, 2026-10-22):** browser audio no longer uses binary WebSocket frames. Replace the mic worklet / playback queue / `playback_done` sender / `interrupted` flush with `src/lib/rtc.ts`: `RTCPeerConnection` with the mic track added, remote track into an `<audio autoplay>`, `offer`/`answer`/`ice` over `ws.ts`. The reference implementation is `backend/app/static/dev.html`. The `state`, `say`, `timings`, `log_file` events stay as specified below.

## Summary

Implement the live interview room at `/interviews/[id]/room`: a typed WebSocket client for the protocol table, a setup screen with a headphones recommendation and a Start button (the user gesture that unlocks the AudioContext), mic frames streamed as binary, server audio played through the `PlaybackQueue`, `interrupted` → `flush()`, queue drain → `playback_done`, a "Question n of total" counter, an inactivity countdown banner, an End button, and navigation to the report or a cancellation screen on `ended`. A node stub server speaks the protocol with canned audio so the page can be developed and demoed before the backend route exists.

## WebSocket protocol (pinned; from the overview)

| Direction | Message | Purpose |
|---|---|---|
| Client → server | `{event: "auth", interview_id, token}` | First frame; Supabase JWT. Failure: server closes with code 4401 |
| Client → server | Binary | Mic audio, 16-bit PCM, 16 kHz, mono |
| Client → server | `{event: "playback_done"}` | Playback queue emptied |
| Client → server | `{event: "end"}` | User ends the interview |
| Server → client | Binary | Interviewer audio, 16-bit PCM, 24 kHz |
| Server → client | `{event: "interrupted"}` | Flush playback at once |
| Server → client | `{event: "progress", position, total}` | Question counter |
| Server → client | `{event: "inactivity_warning", seconds_left}` | Countdown banner |
| Server → client | `{event: "state", state}` | `listening` / `thinking` / `saying`; show it next to the counter (`data-testid="state"`) and log transitions |
| Server → client | `{event: "say", text, kind, redelivered}` | What the Brain is about to say and which branch produced it (`greeting | question | follow_up | clarify | nudge | closing | empty`); render `Interviewer will say: "…"` (`data-testid="say"`) and log `[say] kind: "…"` |
| Server → client | `{event: "ended", status}` | `COMPLETE | CANCELLED | ABORTED | FAILED` |

## Implementation Steps

1. **Typed WS client** — `frontend/src/lib/ws.ts`
   - No reconnect: a dropped socket ends the interview (`ABORTED`) per the overview.
   ```ts
   export type ServerEvent =
     | { event: 'interrupted' }
     | { event: 'progress'; position: number; total: number }
     | { event: 'inactivity_warning'; seconds_left: number }
     | { event: 'ended'; status: 'COMPLETE' | 'CANCELLED' | 'ABORTED' | 'FAILED' };

   export interface CallSocketHandlers {
     onAudio: (pcm24k: ArrayBuffer) => void;
     onEvent: (e: ServerEvent) => void;
     onClose: (code: number, reason: string) => void;
   }

   export type SocketFactory = (url: string) => WebSocket;

   export class CallSocket {
     private ws: WebSocket;
     private ended = false;

     constructor(
       url: string,
       private interviewId: string,
       private token: string,
       private h: CallSocketHandlers,
       factory: SocketFactory = (u) => new WebSocket(u)
     ) {
       this.ws = factory(url);
       this.ws.binaryType = 'arraybuffer';
       this.ws.onopen = () => this.sendJson({ event: 'auth', interview_id: this.interviewId, token: this.token });
       this.ws.onmessage = (m: MessageEvent) => this.handle(m.data);
       this.ws.onclose = (e: CloseEvent) => {
         if (!this.ended) this.h.onClose(e.code, e.reason);
       };
     }

     private handle(data: ArrayBuffer | string | Blob): void {
       if (data instanceof ArrayBuffer) {
         this.h.onAudio(data);
         return;
       }
       if (typeof data !== 'string') return; // Blob never arrives with binaryType=arraybuffer
       let parsed: unknown;
       try {
         parsed = JSON.parse(data);
       } catch {
         return;
       }
       const ev = parsed as ServerEvent;
       if (!ev || typeof ev !== 'object' || !('event' in ev)) return;
       if (ev.event === 'ended') this.ended = true;
       this.h.onEvent(ev);
     }

     private sendJson(obj: unknown): void {
       if (this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj));
     }

     sendAudio(pcm16k: ArrayBuffer): void {
       if (this.ws.readyState === WebSocket.OPEN) this.ws.send(pcm16k);
     }
     playbackDone(): void {
       this.sendJson({ event: 'playback_done' });
     }
     end(): void {
       this.sendJson({ event: 'end' });
     }
     close(): void {
       this.ended = true;
       this.ws.close();
     }
   }
   ```

2. **Room state machine** — `frontend/src/lib/room.ts` (framework-free, unit-testable)
   ```ts
   import type { ServerEvent } from './ws';

   export type Phase = 'setup' | 'connecting' | 'live' | 'ended';
   export interface RoomState {
     phase: Phase;
     position: number;
     total: number;
     secondsLeft: number | null;  // non-null while the banner shows
     endedStatus: ServerEvent extends { event: 'ended'; status: infer S } ? S | null : never;
   }

   export const initialRoom: RoomState = { phase: 'setup', position: 0, total: 0, secondsLeft: null, endedStatus: null };

   export function reduceRoom(s: RoomState, e: ServerEvent | { event: 'transcript_reset' }): RoomState {
     switch (e.event) {
       case 'progress':
         // any new line from the interviewer clears the countdown
         return { ...s, position: e.position, total: e.total, secondsLeft: null };
       case 'inactivity_warning':
         return { ...s, secondsLeft: e.seconds_left };
       case 'interrupted':
         return { ...s, secondsLeft: null };
       case 'ended':
         return { ...s, phase: 'ended', endedStatus: e.status, secondsLeft: null };
       default:
         return s;
     }
   }
   ```
   - The countdown ticks locally once a second from `seconds_left` so the banner stays live between server messages; any `progress`, `interrupted` or audio chunk clears it (the candidate spoke or the interviewer did).

3. **Room page** — `frontend/src/routes/interviews/[id]/room/+page.svelte`
   - Setup screen: "Use headphones so the interviewer's voice isn't picked up as you interrupting." + **Start interview** button. On click (user gesture): `getAudioContext()`, `startMic(ctx, frame => sock.sendAudio(frame))`, construct `PlaybackQueue(ctx, () => sock.playbackDone())`, open `CallSocket(PUBLIC_WS_URL, id, token, handlers)` where `token` comes from `accessToken()`; if no token, redirect to `/login?next=...`.
   - Handlers: `onAudio` → `queue.enqueue(buf)`; `onEvent` → `state = reduceRoom(state, e)`, plus `interrupted` → `queue.flush()` and `ended` → teardown (stop mic, flush, `sock.close()`), then `goto(\`/interviews/${id}/report\`)` for `COMPLETE`, or render the inline cancellation screen for `CANCELLED` (with a "View partial report" link to the same report route), or an "Interview ended" screen for `ABORTED`/`FAILED`; `onClose` (unexpected) → treat as `ABORTED`.
   - Live screen: counter `Question {position} of {total}` (hidden until the first `progress`), a pulsing "Listening…" indicator, the banner `Are you still there? Interview ends in {secondsLeft}s` (role="alert"), and **End interview** button → `sock.end()` (the server replies with `ended`).
   - Teardown on `onDestroy` too (navigation away).
   - Use `data-testid` attributes the e2e suite (AMI-19) relies on: `start-button`, `question-counter`, `inactivity-banner`, `end-button`, `cancelled-screen`, `headphones-note`.
   ```svelte
   <script lang="ts">
     import { onDestroy } from 'svelte';
     import { goto } from '$app/navigation';
     import { page } from '$app/stores';
     import { PUBLIC_WS_URL } from '$env/static/public';
     import { accessToken } from '$lib/supabase';
     import { getAudioContext } from '$lib/audio/context';
     import { startMic, type MicHandle } from '$lib/audio/mic';
     import { PlaybackQueue } from '$lib/audio/playback';
     import { CallSocket } from '$lib/ws';
     import { initialRoom, reduceRoom, type RoomState } from '$lib/room';

     const id = $page.params.id;
     let state: RoomState = initialRoom;
     let sock: CallSocket | null = null;
     let mic: MicHandle | null = null;
     let queue: PlaybackQueue | null = null;
     let ticker: ReturnType<typeof setInterval> | null = null;

     function teardown() {
       mic?.stop(); mic = null;
       queue?.flush(); queue = null;
       sock?.close(); sock = null;
       if (ticker) clearInterval(ticker);
     }

     async function start() {
       const token = await accessToken();
       if (!token) return goto(`/login?next=/interviews/${id}/room`);
       state = { ...state, phase: 'connecting' };
       const ctx = await getAudioContext();
       queue = new PlaybackQueue(ctx, () => sock?.playbackDone());
       sock = new CallSocket(PUBLIC_WS_URL, id, token, {
         onAudio: (buf) => { state = { ...state, secondsLeft: null }; queue?.enqueue(buf); },
         onEvent: (e) => {
           if (e.event === 'interrupted') queue?.flush();
           state = reduceRoom(state, e);
           if (e.event === 'ended') {
             teardown();
             if (e.status === 'COMPLETE') goto(`/interviews/${id}/report`);
           }
         },
         onClose: () => { state = reduceRoom(state, { event: 'ended', status: 'ABORTED' }); teardown(); }
       });
       mic = await startMic(ctx, (frame) => sock?.sendAudio(frame));
       state = { ...state, phase: 'live' };
       ticker = setInterval(() => {
         if (state.secondsLeft !== null && state.secondsLeft > 0) state = { ...state, secondsLeft: state.secondsLeft - 1 };
       }, 1000);
     }

     onDestroy(teardown);
   </script>

   {#if state.phase === 'setup' || state.phase === 'connecting'}
     <p data-testid="headphones-note">Please use headphones so the interviewer's voice isn't heard as you interrupting.</p>
     <button data-testid="start-button" on:click={start} disabled={state.phase === 'connecting'}>Start interview</button>
   {:else if state.phase === 'live'}
     {#if state.total > 0}<p data-testid="question-counter">Question {state.position} of {state.total}</p>{/if}
     {#if state.secondsLeft !== null}
       <div role="alert" data-testid="inactivity-banner">Are you still there? The interview ends in {state.secondsLeft}s.</div>
     {/if}
     <button data-testid="end-button" on:click={() => sock?.end()}>End interview</button>
   {:else if state.endedStatus === 'CANCELLED'}
     <section data-testid="cancelled-screen">
       <h1>Interview cancelled</h1>
       <p>No answer was heard for two minutes. Graded questions were saved.</p>
       <a href={`/interviews/${id}/report`}>View partial report</a>
     </section>
   {:else}
     <section data-testid="ended-screen"><h1>Interview ended</h1><a href="/interviews/new">Start another</a></section>
   {/if}
   ```

4. **Stub WebSocket server** — `frontend/scripts/stub-ws.mjs` (dev only; `npm run stub-ws`)
   - Speaks the protocol: expects `auth` first (closes 4401 if the first frame isn't `auth`), sends `progress 1/3`, then a 1 s 440 Hz 24 kHz tone as 100 ms binary chunks; after each `playback_done` it waits for ~2 s of binary mic frames then advances `progress`; sends `interrupted` whenever mic frames arrive while it's still streaming the tone; sends `inactivity_warning` with `seconds_left` 5..1 if no mic frames arrive for 5 s after `playback_done`, then `ended CANCELLED`; on `end` or after question 3 sends `ended COMPLETE`.
   ```js
   import { WebSocketServer } from 'ws';
   const TOTAL = 3, RATE = 24000;
   function tone(ms, hz = 440) {
     const n = Math.round((RATE * ms) / 1000), b = Buffer.alloc(n * 2);
     for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(Math.sin((2 * Math.PI * hz * i) / RATE) * 8000), i * 2);
     return b;
   }
   const wss = new WebSocketServer({ port: 8000, path: '/ws/call' });
   wss.on('connection', (ws) => {
     let authed = false, position = 0, speaking = false, lastMic = 0, idleTimer = null, warnTimer = null;
     const json = (o) => ws.send(JSON.stringify(o));
     const ended = (status) => { json({ event: 'ended', status }); clearInterval(warnTimer); clearTimeout(idleTimer); ws.close(); };
     const speak = () => {
       position++; if (position > TOTAL) return ended('COMPLETE');
       json({ event: 'progress', position, total: TOTAL });
       speaking = true; let sent = 0;
       const iv = setInterval(() => { if (!speaking || sent >= 10) { clearInterval(iv); speaking = false; return; } ws.send(tone(100)); sent++; }, 100);
     };
     const armIdle = () => {
       clearTimeout(idleTimer); clearInterval(warnTimer);
       idleTimer = setTimeout(() => {
         let left = 5;
         warnTimer = setInterval(() => { if (left === 0) return ended('CANCELLED'); json({ event: 'inactivity_warning', seconds_left: left-- }); }, 1000);
       }, 5000);
     };
     ws.on('message', (data, isBinary) => {
       if (!authed) {
         let m = null; try { m = JSON.parse(data.toString()); } catch {}
         if (!m || m.event !== 'auth' || !m.interview_id || !m.token) return ws.close(4401, 'unauthorized');
         authed = true; return speak();
       }
       if (isBinary) {
         clearTimeout(idleTimer); clearInterval(warnTimer);
         if (speaking) { speaking = false; json({ event: 'interrupted' }); }
         lastMic = Date.now();
         clearTimeout(ws._eot); ws._eot = setTimeout(() => speak(), 2000);
         return;
       }
       const m = JSON.parse(data.toString());
       if (m.event === 'playback_done') armIdle();
       if (m.event === 'end') ended('COMPLETE');
     });
   });
   console.log('stub ws on ws://localhost:8000/ws/call');
   ```
   - Add `"stub-ws": "node scripts/stub-ws.mjs"` to `package.json` scripts. Note that it listens on the backend's port 8000 so `PUBLIC_WS_URL` needs no change; stop the real backend before using it.

5. **Headphones + mic constraints** are in AMI-12; this page only calls `startMic`.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `frontend/src/lib/ws.ts` | Create | `CallSocket` typed client, `ServerEvent` union |
| `frontend/src/lib/room.ts` | Create | `RoomState`, `reduceRoom` |
| `frontend/src/routes/interviews/[id]/room/+page.svelte` | Create | Setup, live, cancelled and ended screens |
| `frontend/scripts/stub-ws.mjs` | Create | Protocol stub with canned audio |
| `frontend/package.json` | Modify | `stub-ws` script |

## Tests

### File: `frontend/src/lib/ws.test.ts`

```ts
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { CallSocket, type ServerEvent } from './ws';

class FakeWS {
  static OPEN = 1;
  static CLOSED = 3;
  readyState = FakeWS.OPEN;
  binaryType = 'blob';
  sent: (string | ArrayBuffer)[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: unknown }) => void) | null = null;
  onclose: ((e: { code: number; reason: string }) => void) | null = null;
  constructor(public url: string) {}
  send(d: string | ArrayBuffer) { this.sent.push(d); }
  close() { this.readyState = FakeWS.CLOSED; this.onclose?.({ code: 1000, reason: '' }); }
}

beforeEach(() => {
  // CallSocket reads WebSocket.OPEN from the global
  (globalThis as unknown as { WebSocket: unknown }).WebSocket = FakeWS;
});

function setup() {
  const onAudio = vi.fn(), onEvent = vi.fn(), onClose = vi.fn();
  let fake!: FakeWS;
  const sock = new CallSocket('ws://x/ws/call', 'iv-1', 'jwt', { onAudio, onEvent, onClose }, (u) => {
    fake = new FakeWS(u);
    return fake as unknown as WebSocket;
  });
  return { sock, fake, onAudio, onEvent, onClose };
}

describe('CallSocket', () => {
  test('sets arraybuffer binary type and sends auth as the first frame on open', () => {
    const { fake } = setup();
    expect(fake.binaryType).toBe('arraybuffer');
    expect(fake.sent).toHaveLength(0);
    fake.onopen?.();
    expect(JSON.parse(fake.sent[0] as string)).toEqual({ event: 'auth', interview_id: 'iv-1', token: 'jwt' });
  });

  test('routes binary frames to onAudio and JSON frames to onEvent', () => {
    const { fake, onAudio, onEvent } = setup();
    const buf = new ArrayBuffer(8);
    fake.onmessage?.({ data: buf });
    expect(onAudio).toHaveBeenCalledWith(buf);
    fake.onmessage?.({ data: JSON.stringify({ event: 'progress', position: 2, total: 5 }) });
    expect(onEvent).toHaveBeenCalledWith({ event: 'progress', position: 2, total: 5 } satisfies ServerEvent);
  });

  test('ignores malformed JSON and frames without an event field', () => {
    const { fake, onEvent } = setup();
    fake.onmessage?.({ data: '{nope' });
    fake.onmessage?.({ data: JSON.stringify({ hello: 1 }) });
    expect(onEvent).not.toHaveBeenCalled();
  });

  test('sendAudio, playbackDone and end send the right frames', () => {
    const { sock, fake } = setup();
    fake.onopen?.();
    const pcm = new ArrayBuffer(640);
    sock.sendAudio(pcm);
    sock.playbackDone();
    sock.end();
    expect(fake.sent[1]).toBe(pcm);
    expect(JSON.parse(fake.sent[2] as string)).toEqual({ event: 'playback_done' });
    expect(JSON.parse(fake.sent[3] as string)).toEqual({ event: 'end' });
  });

  test('does not send on a closed socket', () => {
    const { sock, fake } = setup();
    fake.readyState = FakeWS.CLOSED;
    sock.sendAudio(new ArrayBuffer(2));
    sock.playbackDone();
    expect(fake.sent).toHaveLength(0);
  });

  test('onClose fires for an unexpected drop but not after ended or explicit close', () => {
    const a = setup();
    a.fake.onclose?.({ code: 1006, reason: 'dropped' });
    expect(a.onClose).toHaveBeenCalledWith(1006, 'dropped');

    const b = setup();
    b.fake.onmessage?.({ data: JSON.stringify({ event: 'ended', status: 'COMPLETE' }) });
    b.fake.onclose?.({ code: 1000, reason: '' });
    expect(b.onClose).not.toHaveBeenCalled();

    const c = setup();
    c.sock.close();
    expect(c.onClose).not.toHaveBeenCalled();
  });
});
```

### File: `frontend/src/lib/room.test.ts`

```ts
import { describe, test, expect } from 'vitest';
import { initialRoom, reduceRoom } from './room';

describe('reduceRoom', () => {
  test('progress updates the counter and clears the banner', () => {
    const s = reduceRoom({ ...initialRoom, phase: 'live', secondsLeft: 30 }, { event: 'progress', position: 2, total: 5 });
    expect(s.position).toBe(2);
    expect(s.total).toBe(5);
    expect(s.secondsLeft).toBeNull();
  });

  test('inactivity_warning shows the countdown', () => {
    const s = reduceRoom({ ...initialRoom, phase: 'live' }, { event: 'inactivity_warning', seconds_left: 42 });
    expect(s.secondsLeft).toBe(42);
  });

  test('interrupted clears the banner and keeps the phase', () => {
    const s = reduceRoom({ ...initialRoom, phase: 'live', secondsLeft: 10 }, { event: 'interrupted' });
    expect(s.secondsLeft).toBeNull();
    expect(s.phase).toBe('live');
  });

  test('ended moves to the ended phase with the status', () => {
    const s = reduceRoom({ ...initialRoom, phase: 'live', secondsLeft: 3 }, { event: 'ended', status: 'CANCELLED' });
    expect(s.phase).toBe('ended');
    expect(s.endedStatus).toBe('CANCELLED');
    expect(s.secondsLeft).toBeNull();
  });
});
```

### Manual check with the stub (headed Playwright MCP)
`npm run stub-ws` + `npm run dev`; open `/interviews/any/room` (signed in), click Start, hear the tone, speak (fake WAV) → `interrupted` flushes the tone; stay silent 5 s after playback → banner counts down → cancellation screen.

## Acceptance Criteria

- [ ] `auth` is always the first frame; a 4401 close shows the ended screen
- [ ] Server binary → playback; `interrupted` flushes within one frame; drain sends `playback_done` exactly once per batch
- [ ] Counter reads "Question n of total" and updates on `progress`
- [ ] Banner appears on `inactivity_warning`, ticks down locally, clears on any interviewer audio/progress
- [ ] End button sends `{event:"end"}`; `ended COMPLETE` navigates to the report; `CANCELLED` shows the cancellation screen
- [ ] A dropped socket tears down audio and shows the ended screen (no reconnect)
- [ ] `data-testid`s listed in step 3 are present
- [ ] Stub server runs the whole flow without the backend
- [ ] All tests passing
- [ ] No TypeScript errors (`npm run check`)
- [ ] Linting passes (`npm run lint`)
