Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md

# AMI-12: Mic AudioWorklet (16 kHz) + 24 kHz playback queue (5 pts, blocked by: AMI-02)

**Agent:** frontend-developer · **Wave:** 2 · **Owns:** `frontend/` only.

> **Amended by AMI-23 (WebRTC, 2026-10-22):** browser audio no longer uses binary WebSocket frames. Replace the mic worklet / playback queue / `playback_done` sender / `interrupted` flush with `src/lib/rtc.ts`: `RTCPeerConnection` with the mic track added, remote track into an `<audio autoplay>`, `offer`/`answer`/`ice` over `ws.ts`. The reference implementation is `backend/app/static/dev.html`. The `state`, `say`, `timings`, `log_file` events stay as specified below.

## Summary

Build the two audio primitives the room page (AMI-13) uses: a microphone capture path that requests the mic with `echoCancellation: true`, runs an AudioWorklet that downsamples float32 at the context's native rate to 16 kHz mono 16-bit PCM and posts it in ~20 ms frames; and a gapless playback queue for the 24 kHz 16-bit PCM chunks the server sends, with `flush()` (for `interrupted`) and an `onDrain` callback (which the room uses to send `playback_done`). Keep the two modules free of WebSocket knowledge so they are unit-testable with a mocked `AudioContext`.

## Implementation Steps

1. **Pure DSP helpers** — `frontend/src/lib/audio/pcm.ts` (shared by the worklet and tests)
   ```ts
   /** Linear-interpolation resampler. Carries a fractional read position across calls. */
   export class Downsampler {
     private pos = 0;
     private carry: Float32Array = new Float32Array(0);
     constructor(public readonly inRate: number, public readonly outRate: number) {
       if (outRate > inRate) throw new Error('Downsampler only reduces the rate');
     }
     process(input: Float32Array): Float32Array {
       const ratio = this.inRate / this.outRate;
       const src = new Float32Array(this.carry.length + input.length);
       src.set(this.carry);
       src.set(input, this.carry.length);
       const out: number[] = [];
       let p = this.pos;
       while (p + 1 < src.length) {
         const i = Math.floor(p);
         const frac = p - i;
         out.push(src[i] * (1 - frac) + src[i + 1] * frac);
         p += ratio;
       }
       const consumed = Math.floor(p);
       this.carry = src.slice(consumed);
       this.pos = p - consumed;
       return Float32Array.from(out);
     }
   }

   export function floatToInt16(f: Float32Array): Int16Array {
     const out = new Int16Array(f.length);
     for (let i = 0; i < f.length; i++) {
       const s = Math.max(-1, Math.min(1, f[i]));
       out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
     }
     return out;
   }

   export function int16ToFloat(i16: Int16Array): Float32Array {
     const out = new Float32Array(i16.length);
     for (let i = 0; i < i16.length; i++) out[i] = i16[i] / (i16[i] < 0 ? 0x8000 : 0x7fff);
     return out;
   }

   /** Accumulates Int16 samples and emits fixed-size frames. */
   export class Framer {
     private buf: number[] = [];
     constructor(public readonly frameSamples: number) {}
     push(samples: Int16Array): Int16Array[] {
       for (const s of samples) this.buf.push(s);
       const frames: Int16Array[] = [];
       while (this.buf.length >= this.frameSamples) {
         frames.push(Int16Array.from(this.buf.splice(0, this.frameSamples)));
       }
       return frames;
     }
   }
   ```

2. **AudioWorklet processor** — `frontend/src/lib/audio/mic-worklet.ts`
   - Runs in the worklet scope; imports from `./pcm` (Vite bundles it when loaded with `?worker&url`-style URL import, see step 3).
   - 20 ms at 16 kHz = 320 samples = 640 bytes per frame.
   ```ts
   import { Downsampler, floatToInt16, Framer } from './pcm';

   const TARGET_RATE = 16000;
   const FRAME_SAMPLES = 320; // 20 ms

   class MicProcessor extends AudioWorkletProcessor {
     private ds = new Downsampler(sampleRate, TARGET_RATE); // `sampleRate` is a worklet global
     private framer = new Framer(FRAME_SAMPLES);
     private stopped = false;

     constructor() {
       super();
       this.port.onmessage = (e) => {
         if (e.data === 'stop') this.stopped = true;
       };
     }

     process(inputs: Float32Array[][]): boolean {
       if (this.stopped) return false;
       const ch = inputs[0]?.[0];
       if (!ch) return true;
       const pcm = floatToInt16(this.ds.process(ch));
       for (const frame of this.framer.push(pcm)) {
         this.port.postMessage(frame.buffer, [frame.buffer]);
       }
       return true;
     }
   }

   registerProcessor('mic-processor', MicProcessor);
   ```
   - Add `declare` globals in `frontend/src/lib/audio/worklet.d.ts`:
     ```ts
     declare const sampleRate: number;
     declare class AudioWorkletProcessor {
       readonly port: MessagePort;
       constructor();
       process(inputs: Float32Array[][], outputs: Float32Array[][], params: Record<string, Float32Array>): boolean;
     }
     declare function registerProcessor(name: string, ctor: new () => AudioWorkletProcessor): void;
     ```

3. **Mic capture** — `frontend/src/lib/audio/mic.ts`
   ```ts
   import workletUrl from './mic-worklet?worker&url';

   export interface MicHandle {
     stop(): void;
   }

   export async function startMic(
     ctx: AudioContext,
     onFrame: (pcm16: ArrayBuffer) => void
   ): Promise<MicHandle> {
     const stream = await navigator.mediaDevices.getUserMedia({
       audio: {
         channelCount: 1,
         echoCancellation: true,
         noiseSuppression: true,
         autoGainControl: true
       }
     });
     await ctx.audioWorklet.addModule(workletUrl);
     const source = ctx.createMediaStreamSource(stream);
     const node = new AudioWorkletNode(ctx, 'mic-processor', {
       numberOfInputs: 1,
       numberOfOutputs: 0,
       channelCount: 1
     });
     node.port.onmessage = (e: MessageEvent<ArrayBuffer>) => onFrame(e.data);
     source.connect(node);
     return {
       stop() {
         node.port.postMessage('stop');
         source.disconnect();
         node.disconnect();
         stream.getTracks().forEach((t) => t.stop());
       }
     };
   }
   ```
   - Vite: the `?worker&url` import gives a bundled module URL usable by `addModule`. If the Vite version in use rejects `?worker&url` for worklets, fall back to `new URL('./mic-worklet.ts', import.meta.url).href` and record it in DECISIONS.md.

4. **Playback queue** — `frontend/src/lib/audio/playback.ts`
   - Gapless scheduling: each chunk becomes an `AudioBuffer` started at `nextStartTime = max(ctx.currentTime + lead, nextStartTime)`. `flush()` stops every scheduled source and resets. `onDrain` fires once when the last scheduled source ends and nothing else is queued.
   ```ts
   import { int16ToFloat } from './pcm';

   export const PLAYBACK_RATE = 24000;
   const LEAD_S = 0.02;

   type Ctx = Pick<AudioContext, 'currentTime' | 'createBuffer' | 'createBufferSource' | 'destination' | 'sampleRate'>;

   export class PlaybackQueue {
     private nextStartTime = 0;
     private active = new Set<AudioBufferSourceNode>();
     private drained = true;
     constructor(private ctx: Ctx, private onDrain: () => void) {}

     get pending(): number {
       return this.active.size;
     }

     enqueue(pcm16: ArrayBuffer): void {
       const i16 = new Int16Array(pcm16);
       if (i16.length === 0) return;
       const buf = this.ctx.createBuffer(1, i16.length, PLAYBACK_RATE);
       buf.getChannelData(0).set(int16ToFloat(i16));
       const src = this.ctx.createBufferSource();
       src.buffer = buf;
       src.connect(this.ctx.destination);
       const start = Math.max(this.ctx.currentTime + LEAD_S, this.nextStartTime);
       src.start(start);
       this.nextStartTime = start + buf.duration;
       this.active.add(src);
       this.drained = false;
       src.onended = () => {
         this.active.delete(src);
         if (this.active.size === 0 && !this.drained) {
           this.drained = true;
           this.onDrain();
         }
       };
     }

     /** Interrupted: stop everything now; does NOT fire onDrain. */
     flush(): void {
       for (const s of this.active) {
         s.onended = null;
         try {
           s.stop();
         } catch {
           /* already stopped */
         }
       }
       this.active.clear();
       this.nextStartTime = 0;
       this.drained = true;
     }
   }
   ```
   - Why `flush()` must not fire `onDrain`: after `interrupted`, the candidate is speaking; the server pauses the inactivity clock itself and the next `playback_done` should only come from a genuine end of playback.

5. **AudioContext factory** — `frontend/src/lib/audio/context.ts`
   ```ts
   let ctx: AudioContext | null = null;
   /** Must be called from a user gesture (Start button) so playback is allowed. */
   export async function getAudioContext(): Promise<AudioContext> {
     if (!ctx) ctx = new AudioContext();
     if (ctx.state === 'suspended') await ctx.resume();
     return ctx;
   }
   ```
   - Don't force `sampleRate: 24000` on the context: the worklet handles the mic rate and the playback buffers carry their own rate; the browser resamples 24 kHz buffers to the hardware rate.

## Files to Modify

| File | Action | Description |
|------|--------|-------------|
| `frontend/src/lib/audio/pcm.ts` | Create | `Downsampler`, `Framer`, `floatToInt16`, `int16ToFloat` |
| `frontend/src/lib/audio/mic-worklet.ts` | Create | `AudioWorkletProcessor` → 16 kHz Int16 20 ms frames |
| `frontend/src/lib/audio/worklet.d.ts` | Create | Worklet-scope type declarations |
| `frontend/src/lib/audio/mic.ts` | Create | `startMic(ctx, onFrame)` with `echoCancellation: true` |
| `frontend/src/lib/audio/playback.ts` | Create | `PlaybackQueue` with `enqueue`, `flush`, `onDrain` |
| `frontend/src/lib/audio/context.ts` | Create | `getAudioContext()` unlocked from a user gesture |

## Tests

### File: `frontend/src/lib/audio/pcm.test.ts`

```ts
import { describe, test, expect } from 'vitest';
import { Downsampler, Framer, floatToInt16, int16ToFloat } from './pcm';

describe('Downsampler', () => {
  test('48k → 16k produces one third of the samples', () => {
    const ds = new Downsampler(48000, 16000);
    const input = new Float32Array(4800).fill(0.5);
    const out = ds.process(input);
    expect(out.length).toBeGreaterThanOrEqual(1598);
    expect(out.length).toBeLessThanOrEqual(1600);
    for (const v of out) expect(v).toBeCloseTo(0.5, 6);
  });

  test('preserves a sine wave frequency after resampling', () => {
    const inRate = 48000,
      outRate = 16000,
      f = 440;
    const ds = new Downsampler(inRate, outRate);
    const input = new Float32Array(inRate); // 1 s
    for (let i = 0; i < input.length; i++) input[i] = Math.sin((2 * Math.PI * f * i) / inRate);
    const out = ds.process(input);
    // count zero crossings: a 440 Hz sine has ~880 per second
    let crossings = 0;
    for (let i = 1; i < out.length; i++) if (out[i - 1] < 0 !== out[i] < 0) crossings++;
    expect(crossings).toBeGreaterThan(870);
    expect(crossings).toBeLessThan(890);
  });

  test('carries fractional position across chunk boundaries (no duplicated or dropped samples)', () => {
    const ds = new Downsampler(44100, 16000);
    const total = 44100;
    const whole = new Float32Array(total);
    for (let i = 0; i < total; i++) whole[i] = i / total;
    let chunked: number[] = [];
    for (let i = 0; i < total; i += 128) chunked = chunked.concat(Array.from(ds.process(whole.slice(i, i + 128))));
    const oneShot = Array.from(new Downsampler(44100, 16000).process(whole));
    expect(chunked.length).toBe(oneShot.length);
    for (let i = 0; i < oneShot.length; i++) expect(chunked[i]).toBeCloseTo(oneShot[i], 5);
  });

  test('rejects upsampling', () => {
    expect(() => new Downsampler(16000, 48000)).toThrow();
  });
});

describe('float <-> int16', () => {
  test('clamps and scales', () => {
    const i16 = floatToInt16(Float32Array.from([0, 1, -1, 2, -2, 0.5]));
    expect(Array.from(i16)).toEqual([0, 32767, -32768, 32767, -32768, Math.round(0.5 * 32767)]);
  });

  test('round trips within 1 LSB', () => {
    const f = Float32Array.from([0.25, -0.75, 0.999]);
    const back = int16ToFloat(floatToInt16(f));
    for (let i = 0; i < f.length; i++) expect(back[i]).toBeCloseTo(f[i], 4);
  });
});

describe('Framer', () => {
  test('emits fixed 320-sample frames and keeps the remainder', () => {
    const fr = new Framer(320);
    expect(fr.push(new Int16Array(500))).toHaveLength(1);
    expect(fr.push(new Int16Array(140))).toHaveLength(1); // 180 + 140 = 320
    expect(fr.push(new Int16Array(100))).toHaveLength(0);
  });

  test('frames are 640 bytes (20 ms at 16 kHz)', () => {
    const [frame] = new Framer(320).push(new Int16Array(320));
    expect(frame.byteLength).toBe(640);
  });
});
```

### File: `frontend/src/lib/audio/playback.test.ts`

```ts
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { PlaybackQueue, PLAYBACK_RATE } from './playback';

type FakeSource = {
  buffer: { duration: number } | null;
  onended: (() => void) | null;
  start: ReturnType<typeof vi.fn>;
  stop: ReturnType<typeof vi.fn>;
  connect: ReturnType<typeof vi.fn>;
};

function makeCtx() {
  const sources: FakeSource[] = [];
  const ctx = {
    currentTime: 10,
    sampleRate: 48000,
    destination: {},
    createBuffer: (_ch: number, length: number, rate: number) => {
      const data = new Float32Array(length);
      return { duration: length / rate, getChannelData: () => data, length, sampleRate: rate };
    },
    createBufferSource: () => {
      const s: FakeSource = {
        buffer: null,
        onended: null,
        start: vi.fn(),
        stop: vi.fn(),
        connect: vi.fn()
      };
      sources.push(s);
      return s;
    }
  };
  return { ctx: ctx as unknown as AudioContext, sources };
}

function chunk(samples: number): ArrayBuffer {
  return new Int16Array(samples).fill(1000).buffer;
}

describe('PlaybackQueue', () => {
  let onDrain: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    onDrain = vi.fn();
  });

  test('schedules chunks back to back without gaps', () => {
    const { ctx, sources } = makeCtx();
    const q = new PlaybackQueue(ctx, onDrain);
    q.enqueue(chunk(2400)); // 100 ms
    q.enqueue(chunk(4800)); // 200 ms
    const t0 = sources[0].start.mock.calls[0][0] as number;
    const t1 = sources[1].start.mock.calls[0][0] as number;
    expect(t0).toBeCloseTo(10.02, 6);
    expect(t1).toBeCloseTo(t0 + 2400 / PLAYBACK_RATE, 6);
    expect(sources[1].connect).toHaveBeenCalled();
  });

  test('fires onDrain exactly once when the last source ends', () => {
    const { ctx, sources } = makeCtx();
    const q = new PlaybackQueue(ctx, onDrain);
    q.enqueue(chunk(2400));
    q.enqueue(chunk(2400));
    sources[0].onended?.();
    expect(onDrain).not.toHaveBeenCalled();
    sources[1].onended?.();
    expect(onDrain).toHaveBeenCalledTimes(1);
    expect(q.pending).toBe(0);
  });

  test('fires onDrain again for a later batch', () => {
    const { ctx, sources } = makeCtx();
    const q = new PlaybackQueue(ctx, onDrain);
    q.enqueue(chunk(240));
    sources[0].onended?.();
    q.enqueue(chunk(240));
    sources[1].onended?.();
    expect(onDrain).toHaveBeenCalledTimes(2);
  });

  test('flush stops every scheduled source, resets the clock and does not fire onDrain', () => {
    const { ctx, sources } = makeCtx();
    const q = new PlaybackQueue(ctx, onDrain);
    q.enqueue(chunk(2400));
    q.enqueue(chunk(2400));
    q.flush();
    expect(sources[0].stop).toHaveBeenCalled();
    expect(sources[1].stop).toHaveBeenCalled();
    expect(onDrain).not.toHaveBeenCalled();
    expect(q.pending).toBe(0);
    q.enqueue(chunk(2400));
    expect(sources[2].start.mock.calls[0][0]).toBeCloseTo(10.02, 6);
  });

  test('ignores empty chunks', () => {
    const { ctx, sources } = makeCtx();
    const q = new PlaybackQueue(ctx, onDrain);
    q.enqueue(new ArrayBuffer(0));
    expect(sources).toHaveLength(0);
  });
});
```

### Manual check (headed Playwright MCP)
Open the stub room from AMI-13 (or a scratch page) with Chromium flags `--use-fake-device-for-media-stream --use-fake-ui-for-media-stream --use-file-for-fake-audio-capture=tests/e2e/fixtures/answer.wav`; verify 640-byte frames arrive ~50/s and that a 24 kHz test tone plays without clicks.

## Acceptance Criteria

- [ ] Mic requested with `echoCancellation: true` (visible in `getUserMedia` constraints)
- [ ] Worklet posts 640-byte Int16 frames at 16 kHz regardless of the context sample rate (44.1 k and 48 k both tested)
- [ ] `PlaybackQueue.enqueue` schedules gaplessly; `flush()` silences immediately and never fires `onDrain`
- [ ] `onDrain` fires once per drained batch
- [ ] No WebSocket imports in `src/lib/audio/*`
- [ ] All tests passing
- [ ] No TypeScript errors (`npm run check`)
- [ ] Linting passes (`npm run lint`)
