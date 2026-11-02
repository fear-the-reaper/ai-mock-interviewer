// Package call is the object shared by the transports, the Live bridge and the interview loop
// for one interview (backend/app/call.py): the queues, the per-answer audio buffer, the
// speaking state, the mic accounting and the inactivity clock.
package call

import (
	"encoding/binary"
	"fmt"
	"math"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// MicBytesPerS is 16 kHz mono 16-bit.
const MicBytesPerS = 32000

// MicChunk travels on ToLive: 16 kHz PCM, or the "Done answering" marker (AMI-40) behind the
// audio already queued.
type MicChunk struct {
	PCM         []byte
	EndOfAnswer bool
}

// AudioSink is the outbound transport for interviewer audio (24 kHz PCM): the WebRTC track,
// which paces it and reports PlaybackDone(turn) when a turn's marker has been played.
type AudioSink interface {
	Put(pcm []byte)
	EndTurn(turn int)
	Flush()
}

// Call is shared between the transports, the Live bridge and the loop.
type Call struct {
	ID     string
	UserID string
	IL     *logx.Interview // nil when INTERVIEW_LOGS=0
	Clock  *InactivityClock
	Conn   *ConnInfo
	ToLive chan MicChunk
	Inbox  chan Event

	toClient chan any // Msg or []byte (WebSocket audio)
	pending  sync.WaitGroup
	closed   atomic.Bool
	// done is closed when the session ends: every blocking send selects on it, so a goroutine
	// that outlives the loop (a late playback_done, the reader) never blocks forever.
	done     chan struct{}
	doneOnce sync.Once

	liveLog *logx.Logger

	mu    sync.Mutex
	state State
	sink  AudioSink // nil: WebSocket transport (binary frames on toClient)

	answer         []byte
	overflowWarned bool

	micBytes, micFrames            int
	micBytesSinceLog, micFramesLog int
	micBytesWhileSaying            int
	micEchoWarned                  bool
	micFrameMin, micFrameMax       int
	micStatesSinceLog              []State
	liveBytesSinceLog, liveChunks  int
	liveEnergySinceLog, liveRMSMax float64
	micActivityAt                  time.Time
	ToLiveDropped                  atomic.Int64
}

// New makes a Call; clock may be nil for tests that don't use it.
func New(id, userID string, il *logx.Interview, clock *InactivityClock) *Call {
	return &Call{
		ID:       id,
		UserID:   userID,
		IL:       il,
		Clock:    clock,
		Conn:     NewConnInfo(),
		ToLive:   make(chan MicChunk, 1024), // ~20 s of 20 ms chunks
		Inbox:    make(chan Event, 1024),
		toClient: make(chan any, 4096),
		done:     make(chan struct{}),
		liveLog:  il.Logger("live"),
		state:    Listening,
	}
}

// Log is an actor logger bound to this interview's file.
func (c *Call) Log(actor string) *logx.Logger { return c.IL.Logger(actor) }

// ---- to the client ---------------------------------------------------------------------------

// Send queues a JSON event (or WebSocket audio bytes) for the writer. Never blocks the caller
// for long: the queue holds 4096 items.
func (c *Call) Send(item any) {
	if c.closed.Load() {
		return
	}
	c.pending.Add(1)
	select {
	case c.toClient <- item:
	case <-c.done:
		c.pending.Done()
	}
}

// Outbox is the writer's side of the queue; the writer calls ItemDone once per item.
func (c *Call) Outbox() <-chan any { return c.toClient }

// ItemDone marks one item written (or dropped).
func (c *Call) ItemDone() { c.pending.Done() }

// Flush waits until every queued item has been handled (asyncio.Queue.join) or the timeout.
func (c *Call) Flush(timeout time.Duration) bool {
	ch := make(chan struct{})
	go func() { c.pending.Wait(); close(ch) }()
	select {
	case <-ch:
		return true
	case <-time.After(timeout):
		return false
	}
}

// CloseOutbox stops accepting items (the writer is gone).
func (c *Call) CloseOutbox() { c.closed.Store(true) }

// Put puts an event on the inbox; after End it drops it (nobody reads the inbox any more).
func (c *Call) Put(ev Event) {
	select {
	case c.Inbox <- ev:
	case <-c.done:
	}
}

// PutMic queues mic audio (or the end-of-answer marker) for Live; false after End.
func (c *Call) PutMic(ch MicChunk) bool {
	select {
	case c.ToLive <- ch:
		return true
	case <-c.done:
		return false
	}
}

// End marks the session over: blocked and later sends to the inbox, the mic queue and the
// client queue return at once. Safe to call twice.
func (c *Call) End() { c.doneOnce.Do(func() { close(c.done) }) }

// Done is closed by End.
func (c *Call) Done() <-chan struct{} { return c.done }

// ---- state ------------------------------------------------------------------------------------

// State is the current speaking state.
func (c *Call) State() State {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.state
}

// SetState logs the transition under [live] and queues a `state` event; no-op if unchanged.
// detail is key, value pairs: SetState(Saying, "turn", 3).
//
// The bridge's receive goroutine and the loop both change the state; the log line and the event
// are queued under the lock, so the browser sees the transitions in the order they happened
// (Python's single thread gave that for free). The queue holds 4096 items, so Send doesn't
// block here in practice.
func (c *Call) SetState(next State, detail ...any) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if next == c.state {
		return
	}
	old := c.state
	c.state = next
	c.micBytesWhileSaying = 0
	c.micEchoWarned = false
	var extra strings.Builder
	for i := 0; i+1 < len(detail); i += 2 {
		fmt.Fprintf(&extra, " %v=%v", detail[i], detail[i+1])
	}
	c.liveLog.Infof("state %s→%s%s", strings.ToUpper(string(old)), strings.ToUpper(string(next)),
		extra.String())
	c.Send(Ev("state", "state", string(next)))
}

// ---- interviewer audio out --------------------------------------------------------------------

// SetSink switches interviewer audio to the WebRTC track (AMI-23: at the offer, so audio
// approved while ICE is still negotiating queues on the track).
func (c *Call) SetSink(s AudioSink) { c.mu.Lock(); c.sink = s; c.mu.Unlock() }

// Transport is "rtc" once an offer arrived, else "ws".
func (c *Call) Transport() string {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.sink != nil {
		return "rtc"
	}
	return "ws"
}

func (c *Call) getSink() AudioSink { c.mu.Lock(); defer c.mu.Unlock(); return c.sink }

// PutAudio forwards approved interviewer audio on the active transport.
func (c *Call) PutAudio(pcm []byte) {
	if s := c.getSink(); s != nil {
		s.Put(pcm)
		return
	}
	c.Send(pcm)
}

// EndAudioTurn (rtc only) marks the end of a spoken turn; the track reports PlaybackDone(turn).
func (c *Call) EndAudioTurn(turn int) {
	if s := c.getSink(); s != nil {
		s.EndTurn(turn)
	}
}

// FlushAudio drops interviewer audio not played yet (the candidate interrupted; rtc only).
func (c *Call) FlushAudio() {
	if s := c.getSink(); s != nil {
		s.Flush()
	}
}

// ---- mic accounting ---------------------------------------------------------------------------

// RMS16 is the RMS of 16-bit little-endian mono PCM, normalised to 0..1 (pcm16_rms).
func RMS16(chunk []byte) float64 {
	n := len(chunk) / 2
	if n == 0 {
		return 0
	}
	var sum float64
	for i := 0; i < n; i++ {
		s := float64(int16(binary.LittleEndian.Uint16(chunk[2*i:])))
		sum += s * s
	}
	return math.Sqrt(sum/float64(n)) / 32768.0
}

// MicReceived accounts for one mic frame and returns an INFO line once per second of audio,
// with the frame sizes and every state seen in that second (AMI-59), else "".
func (c *Call) MicReceived(nBytes int) string {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.micBytes += nBytes
	c.micFrames++
	if c.micFramesLog == 0 {
		c.micFrameMin, c.micFrameMax = nBytes, nBytes
	} else {
		c.micFrameMin = min(c.micFrameMin, nBytes)
		c.micFrameMax = max(c.micFrameMax, nBytes)
	}
	c.micBytesSinceLog += nBytes
	c.micFramesLog++
	if n := len(c.micStatesSinceLog); n == 0 || c.micStatesSinceLog[n-1] != c.state {
		c.micStatesSinceLog = append(c.micStatesSinceLog, c.state)
	}
	if c.state == Saying {
		c.micBytesWhileSaying += nBytes
	}
	if c.micBytesSinceLog < MicBytesPerS {
		return ""
	}
	sizes := itoa(c.micFrameMin)
	if c.micFrameMin != c.micFrameMax {
		sizes += "-" + itoa(c.micFrameMax)
	}
	states := make([]string, len(c.micStatesSinceLog))
	for i, s := range c.micStatesSinceLog {
		states[i] = string(s)
	}
	line := fmt.Sprintf("got the audio from FE: %d frames, %d bytes (%s per frame) state=%s",
		c.micFramesLog, c.micBytesSinceLog, sizes, strings.Join(states, "→"))
	c.micBytesSinceLog, c.micFramesLog = 0, 0
	c.micStatesSinceLog = c.micStatesSinceLog[:0]
	return line
}

// MicToLive is the bridge's per-chunk accounting, under one lock (Python does these as
// separate calls on one thread):
//   - keep the chunk for Check/Flow/grading, trimmed to maxBytes (overflow: first time the cap
//     is hit in an episode);
//   - activity: the RMS when it should produce a MicActivity event (energy above threshold,
//     not while SAYING, at most once a second), else -1;
//   - line: the once-a-second `process user audio` line, else "";
//   - echo: true once per SAYING turn after > 1 s of mic audio during it.
func (c *Call) MicToLive(chunk []byte, rms, threshold float64, maxBytes int, now time.Time) (
	overflow bool, activity float64, line string, echo bool,
) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.answer = append(c.answer, chunk...)
	if len(c.answer) <= maxBytes {
		c.overflowWarned = false
	} else {
		// Reslice (O(1)); the next growth of the slice copies only the kept window.
		c.answer = c.answer[len(c.answer)-maxBytes:]
		if !c.overflowWarned {
			c.overflowWarned, overflow = true, true
		}
	}
	activity = -1
	if threshold > 0 && c.state != Saying && rms >= threshold &&
		(c.micActivityAt.IsZero() || now.Sub(c.micActivityAt) >= time.Second) {
		c.micActivityAt = now
		activity = rms
	}
	n := len(chunk)
	c.liveBytesSinceLog += n
	c.liveChunks++
	c.liveEnergySinceLog += rms * rms * float64(n/2)
	c.liveRMSMax = math.Max(c.liveRMSMax, rms)
	if c.liveBytesSinceLog >= MicBytesPerS {
		samples := c.liveBytesSinceLog / 2
		mean := 0.0
		if samples > 0 {
			mean = math.Sqrt(c.liveEnergySinceLog / float64(samples))
		}
		line = fmt.Sprintf("process user audio: %.1fs → Live (%d chunks), buffer=%.1fs state=%s "+
			"rms mean=%.3f max=%.3f", float64(c.liveBytesSinceLog)/MicBytesPerS, c.liveChunks,
			float64(len(c.answer))/MicBytesPerS, c.state, mean, c.liveRMSMax)
		c.liveBytesSinceLog, c.liveChunks = 0, 0
		c.liveEnergySinceLog, c.liveRMSMax = 0, 0
	}
	if c.state == Saying && !c.micEchoWarned && c.micBytesWhileSaying > MicBytesPerS {
		c.micEchoWarned, echo = true, true
	}
	return overflow, activity, line, echo
}

// AnswerSeconds is the length of the per-answer buffer.
func (c *Call) AnswerSeconds() float64 {
	c.mu.Lock()
	defer c.mu.Unlock()
	return float64(len(c.answer)) / MicBytesPerS
}

// PeekAnswer is everything heard since Live's last turn began.
func (c *Call) PeekAnswer() []byte {
	c.mu.Lock()
	defer c.mu.Unlock()
	return append([]byte(nil), c.answer...)
}

// ClearAnswer empties the per-answer buffer.
func (c *Call) ClearAnswer() { c.mu.Lock(); c.answer = c.answer[:0]; c.mu.Unlock() }
