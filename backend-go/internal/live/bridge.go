package live

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

const (
	// OutBytesPerS is Live's audio: 24 kHz, 16-bit mono.
	OutBytesPerS = 24000 * 2
	// AckMaxBytes is "an acknowledgement under two seconds".
	AckMaxBytes = 2 * OutBytesPerS
	// RepromptText asks Live for the tool call it skipped.
	RepromptText = "Call next_line now."
	// SilentText is the nudge after INACTIVITY_WARN_S of silence.
	SilentText = "[silent 60s]"
	// BeginText starts the interview.
	BeginText = "Begin."
	// FeedbackReadyText tells Live the spoken feedback is ready (AMI-30).
	FeedbackReadyText = "[feedback ready]"
	// MaxReconnects with the resumption handle before the session fails.
	MaxReconnects = 3
)

// TurnEntry is one turn of the summary's turn log (session.py's entry dict, same keys). The
// transcript gate (AMI-31) is a later phase: gate is "-"/nil, fidelity and hold_ms are nil.
type TurnEntry struct {
	Turn              int      `json:"turn"`
	Interrupted       bool     `json:"interrupted"`
	OffScript         bool     `json:"off_script"`
	EosToToolMS       *float64 `json:"eos_to_tool_ms"`
	BrainMS           *float64 `json:"brain_ms"`
	OffScriptTotal    int      `json:"off_script_total"`
	Fidelity          *float64 `json:"fidelity"`
	Say               *string  `json:"say"`
	Heard             string   `json:"heard"`
	ForwardedBytes    int      `json:"forwarded_bytes"`
	ForwardedS        float64  `json:"forwarded_s"`
	DroppedBytes      int      `json:"dropped_bytes"`
	ResponseToAudioMS *float64 `json:"response_to_audio_ms"`
	Delivered         bool     `json:"delivered"`
	Ack               bool     `json:"ack"`
	Gate              *string  `json:"gate"`
	HoldMS            *float64 `json:"hold_ms"`
}

type turnState struct {
	index             int
	toolCalled        bool
	approved          bool
	ackAudio          bool
	delivered         bool
	responseSpoken    bool
	lineDueAtStart    *bool
	eosMeasured       bool
	hadAudio          bool
	held              []byte
	overflow          bool
	outputTranscript  []string
	said              *string
	eosToToolMS       *float64
	brainMS           *float64
	responseToAudioMS *float64
	forwardedBytes    int
	droppedBytes      int
}

func ptrF(v float64) *float64 { return &v }

func fmtMS(v *float64) string {
	if v == nil {
		return "-"
	}
	if *v > 1 {
		return fmt.Sprintf("%.0f", *v)
	}
	return fmt.Sprintf("%.2f", *v)
}

// Bridge is one Live session per interview: it relays mic audio up and interviewer audio down,
// keeps the per-answer buffer, forwards `interrupted`, stores the resumption handle and
// enforces the output gate: within a Live turn, audio reaches the browser only after Live has
// called next_line in that turn (or the approval carried from the turn before). It never
// decides what to say: it puts ToolCall on the inbox and the loop answers through
// SendToolResponse. AMI-29 acknowledgement turns are kept; the AMI-31 transcript gate, the
// fidelity check and the short-line rules are a later phase (PORT_PLAN.md).
type Bridge struct {
	call    *call.Call
	set     config.Settings
	connect Connector
	now     func() time.Time
	log     *logx.Logger

	connected     chan struct{}
	connectedOnce sync.Once

	sendMu  sync.Mutex // one sender at a time on the session
	mu      sync.Mutex // the state below
	session Session
	closing bool

	resumeHandle   string
	OffScriptTurns int
	TurnLog        []TurnEntry
	turn           *turnState
	pendingNudge   bool
	DoneAnswering  int

	eosOpen           bool
	lastSpeechAt      time.Time
	toolCallAt        time.Time
	responseSent      bool
	linePending       *string
	lineSentAt        time.Time
	reprompted        bool
	begun             bool
	discardedPreBegin int
}

// NewBridge makes the bridge; connect opens the Live session.
func NewBridge(c *call.Call, s config.Settings, connect Connector) *Bridge {
	return &Bridge{
		call: c, set: s, connect: connect, now: time.Now, log: c.Log("live"),
		connected: make(chan struct{}), turn: &turnState{index: 0},
	}
}

// Connected is closed once the first session is up.
func (b *Bridge) Connected() <-chan struct{} { return b.connected }

// Snapshot returns the turn log and counters for the summary.
func (b *Bridge) Snapshot() (turns []TurnEntry, offScript, doneAnswering int) {
	b.mu.Lock()
	defer b.mu.Unlock()
	return append([]TurnEntry(nil), b.TurnLog...), b.OffScriptTurns, b.DoneAnswering
}

func (b *Bridge) isClosing() bool { b.mu.Lock(); defer b.mu.Unlock(); return b.closing }

// ---- lifecycle --------------------------------------------------------------------------------

// Run connects and serves the session until it ends, ctx is cancelled or Close is called.
func (b *Bridge) Run(ctx context.Context) {
	ctx = logx.WithInterview(ctx, b.call.IL)
	attempts := 0
	for !b.isClosing() && ctx.Err() == nil {
		b.mu.Lock()
		handle := b.resumeHandle
		b.mu.Unlock()
		s, err := b.connect(ctx, BuildConfig(b.set, handle, ""))
		if err == nil {
			b.mu.Lock()
			b.session = s
			closing := b.closing
			b.mu.Unlock()
			if closing {
				b.closeSession(s)
				return
			}
			b.connectedOnce.Do(func() { close(b.connected) })
			attempts = 0
			err = b.runSession(ctx, s)
			if err == nil {
				return
			}
		}
		if b.isClosing() || ctx.Err() != nil {
			b.log.Infof("session closed by us (%T)", err)
			return
		}
		attempts++
		b.mu.Lock()
		handle = b.resumeHandle
		b.mu.Unlock()
		if handle != "" && attempts <= MaxReconnects {
			b.log.Warnf("reconnecting (%d/%d) with resumption handle: %v", attempts, MaxReconnects, err)
			select {
			case <-time.After(time.Duration(attempts) * 500 * time.Millisecond):
			case <-ctx.Done():
				return
			}
			continue
		}
		b.log.Errorf("session failed: %v", err)
		b.call.Put(call.LiveError{Err: err})
		return
	}
}

// runSession pumps the mic and consumes messages; nil when the session ended because we
// closed it.
func (b *Bridge) runSession(ctx context.Context, s Session) error {
	micCtx, stop := context.WithCancel(ctx)
	defer stop()
	go func() {
		<-micCtx.Done()
		if ctx.Err() != nil {
			b.closeSession(s) // cancelled from outside: unblock Receive
		}
	}()
	var wg sync.WaitGroup
	wg.Add(1)
	go func() { defer wg.Done(); b.pumpMic(micCtx) }()
	err := b.receive(s)
	stop()
	wg.Wait()
	if b.isClosing() || ctx.Err() != nil {
		return nil
	}
	if err == nil {
		err = errors.New("live connection closed")
	}
	return err
}

// Close stops the bridge: the session is closed and Run returns.
func (b *Bridge) Close() {
	b.mu.Lock()
	b.closing = true
	s := b.session
	off, turns := b.OffScriptTurns, len(b.TurnLog)
	b.mu.Unlock()
	if s != nil {
		b.closeSession(s)
	}
	b.log.Infof("closed off_script_total=%d gated_drops=%d turns=%d", off, 0, turns)
}

// closeSession closes the Live connection at teardown; a failure only means it was gone.
func (b *Bridge) closeSession(s Session) {
	if err := s.Close(); err != nil {
		b.log.Debugf("live session close: %v", err)
	}
}

func (b *Bridge) send(f func(Session) error) error {
	b.mu.Lock()
	s := b.session
	b.mu.Unlock()
	if s == nil {
		return errors.New("live session not connected")
	}
	b.sendMu.Lock()
	defer b.sendMu.Unlock()
	return f(s)
}

// ---- outbound ---------------------------------------------------------------------------------

// SendText sends "Begin.", "[silent 60s]", "Call next_line now." or "[feedback ready]".
func (b *Bridge) SendText(text string) error {
	b.mu.Lock()
	if text == SilentText {
		b.pendingNudge = true
	}
	if text == BeginText {
		b.mu.Unlock()
		// Mic audio queued while Live was connecting is not part of any answer: drop it.
		dropped := 0
		for drained := false; !drained; {
			select {
			case ch := <-b.call.ToLive:
				dropped += len(ch.PCM)
			default:
				drained = true
			}
		}
		if dropped > 0 {
			b.log.Infof("discarded %.1fs of mic audio that arrived before 'Begin.'", float64(dropped)/32000)
		}
		b.mu.Lock()
		b.begun = true
	}
	b.eosOpen = false // a call after this text is system-triggered
	b.mu.Unlock()
	b.log.Infof("send text turn %s", pyQuote(text))
	return b.send(func(s Session) error { return s.SendText(text) })
}

// SendToolResponse answers next_line with the Brain's line.
func (b *Bridge) SendToolResponse(callID, say string, end bool) error {
	now := b.now()
	b.mu.Lock()
	t := b.turn
	if say != "" {
		b.linePending = &say
		b.lineSentAt = now
	}
	b.responseSent = true
	if !b.toolCallAt.IsZero() {
		t.brainMS = ptrF(float64(now.Sub(b.toolCallAt).Microseconds()) / 1000)
	}
	idx, brain := t.index, t.brainMS
	b.mu.Unlock()
	b.log.Infof("turn=%d tool_response id=%s end=%s brain=%sms say=%s", idx, callID, pyBool(end),
		fmtMS(brain), pyQuote(say))
	resp := NextLineResponse(callID, say, end, b.set.NextLineBlocking)
	return b.send(func(s Session) error { return s.SendToolResponse(resp) })
}

// ---- mic → Live --------------------------------------------------------------------------------

func (b *Bridge) pumpMic(ctx context.Context) {
	c := b.call
	maxBytes := int(b.set.AnswerBufferMaxS * 32000)
	for {
		var chunk call.MicChunk
		select {
		case <-ctx.Done():
			return
		case chunk = <-c.ToLive:
		}
		if chunk.EndOfAnswer {
			b.endOfAnswer()
			continue
		}
		if len(chunk.PCM) == 0 {
			continue
		}
		b.mu.Lock()
		begun := b.begun
		if !begun {
			b.discardedPreBegin += len(chunk.PCM) // queued while Live was connecting
		}
		discarded := b.discardedPreBegin
		if begun {
			b.discardedPreBegin = 0
		}
		b.mu.Unlock()
		if !begun {
			continue
		}
		if discarded > 0 {
			b.log.Infof("discarded %.1fs of mic audio that arrived before 'Begin.'", float64(discarded)/32000)
		}
		now := b.now()
		level := call.RMS16(chunk.PCM) // once per chunk: the activity check and the log
		overflow, activity, line, echo := c.MicToLive(chunk.PCM, level, b.set.MicEnergyThreshold, maxBytes, now)
		if overflow {
			b.log.Warnf("answer buffer over %.0fs; keeping only the most recent audio", b.set.AnswerBufferMaxS)
		}
		if activity >= 0 {
			// Live transcribes only at the end of an utterance; raw energy keeps the
			// inactivity clock honest during a long answer.
			b.log.Debugf("mic energy rms=%.3f → MicActivity (clock reset)", activity)
			c.Put(call.MicActivity{At: now, RMS: activity})
		}
		if line != "" { // AMI-59: one line per second of audio
			b.log.Infof("%s", line)
		}
		if echo {
			b.log.Warnf("mic audio for > 1 s while SAYING: possible echo, candidate without " +
				"headphones, or an interruption")
		}
		if err := b.send(func(s Session) error { return s.SendAudio(chunk.PCM) }); err != nil {
			b.log.Debugf("mic chunk not sent: %v", err)
		}
	}
}

func (b *Bridge) endOfAnswer() {
	b.mu.Lock()
	if !b.begun {
		b.mu.Unlock()
		b.log.Infof("done_answering before 'Begin.': ignored")
		return
	}
	b.DoneAnswering++
	n := b.DoneAnswering
	b.mu.Unlock()
	b.log.Infof("done_answering (%d): the candidate ended the turn → Live audio_stream_end", n)
	if err := b.send(func(s Session) error { return s.SendAudioStreamEnd() }); err != nil {
		b.log.Warnf("audio_stream_end not sent: %v", err)
	}
}

// ---- Live → us ---------------------------------------------------------------------------------

func (b *Bridge) receive(s Session) error {
	for {
		msg, err := s.Receive()
		if err != nil {
			return err
		}
		if b.isClosing() {
			return nil
		}
		if msg == nil {
			continue
		}
		if tc := msg.ToolCall; tc != nil && len(tc.FunctionCalls) > 0 {
			for _, fc := range tc.FunctionCalls {
				b.log.Debugf("toolCall name=%s id=%s", fc.Name, fc.ID)
				if fc.Name == ToolName {
					b.onToolCall(fc.ID)
				}
			}
			continue
		}
		if upd := msg.SessionResumptionUpdate; upd != nil && upd.Resumable && upd.NewHandle != "" {
			b.mu.Lock()
			b.resumeHandle = upd.NewHandle
			b.mu.Unlock()
			b.log.Debugf("session_resumption_update handle stored")
		}
		if msg.GoAway != nil {
			b.mu.Lock()
			has := b.resumeHandle != ""
			b.mu.Unlock()
			b.log.Warnf("go_away received; will reconnect with handle=%s", pyBool(has))
		}
		sc := msg.ServerContent
		if sc == nil {
			continue
		}
		if it := sc.InputTranscription; it != nil && it.Text != "" {
			b.onInputTranscript(it.Text)
		}
		if ot := sc.OutputTranscription; ot != nil && ot.Text != "" {
			b.log.Debugf("output_transcription %s", pyQuote(ot.Text))
			b.mu.Lock()
			t := b.turn
			t.outputTranscript = append(t.outputTranscript, ot.Text)
			if t.lineDueAtStart == nil {
				v := b.linePending != nil
				t.lineDueAtStart = &v
			}
			b.mu.Unlock()
		}
		if sc.Interrupted {
			b.onInterrupted()
			continue
		}
		if mt := sc.ModelTurn; mt != nil {
			for _, part := range mt.Parts {
				if part != nil && part.InlineData != nil && len(part.InlineData.Data) > 0 {
					b.gate(part.InlineData.Data)
				}
			}
		}
		if sc.TurnComplete {
			b.endTurn(false)
		}
	}
}

func (b *Bridge) onInputTranscript(text string) {
	now := b.now()
	b.mu.Lock()
	b.lastSpeechAt = now
	b.eosOpen = true
	b.reprompted = false // a new candidate turn: the re-prompt budget resets
	t := b.turn
	cleared := false
	if t.approved && !t.toolCalled {
		t.approved = false // carried approval must not outlive the candidate's next answer
		cleared = true
	}
	idx := t.index
	b.mu.Unlock()
	if cleared {
		b.log.Debugf("gate: turn=%d carried approval cleared", idx)
	}
	b.log.Debugf("input_transcription %s", pyQuote(text))
	b.log.Infof("heard user: \"%s\"", strings.TrimSpace(text))
	b.call.Put(call.InputTranscript{Text: text, At: now})
}

func (b *Bridge) onInterrupted() {
	b.mu.Lock()
	t := b.turn
	forwarded := t.forwardedBytes
	b.mu.Unlock()
	b.log.Debugf("interrupted turn=%d", t.index)
	if forwarded > 0 {
		// The browser is playing this turn's audio: flush it (rtc: server-side).
		b.call.SetState(call.Listening, "turn", t.index, "reason", "interrupted")
		b.call.FlushAudio()
		b.call.Send(call.Ev("interrupted"))
	} else {
		b.log.Infof("interrupted turn=%d had no forwarded audio; browser not flushed", t.index)
	}
	b.endTurn(true)
}

func (b *Bridge) onToolCall(callID string) {
	now := b.now()
	prior := b.call.State() // the loop's next_line handler branches on this
	b.mu.Lock()
	t := b.turn
	idx := t.index
	b.mu.Unlock()
	b.call.SetState(call.Thinking, "reason", "next_line", "turn", idx)
	b.mu.Lock()
	t.toolCalled = true
	t.approved = true
	t.responseSpoken = false // approval is per response: the new one has not been rendered
	b.responseSent = false
	b.reprompted = false
	b.toolCallAt = now
	nudge := b.pendingNudge
	b.pendingNudge = false
	var eos *float64
	if b.eosOpen && !nudge && !b.lastSpeechAt.IsZero() {
		eos = ptrF(float64(now.Sub(b.lastSpeechAt).Microseconds()) / 1000)
		if !t.eosMeasured {
			t.eosToToolMS, t.eosMeasured = eos, true
		}
	}
	b.eosOpen = false
	var held []byte
	if len(t.held) > 0 { // the ≤2 s acknowledgement, now approved
		held = t.held
		t.held = nil
		t.forwardedBytes += len(held)
		t.ackAudio = true // an acknowledgement, not the line: the state stays THINKING
	}
	b.mu.Unlock()
	if held != nil {
		b.log.Debugf("gate: turn=%d releasing held ack %d bytes", idx, len(held))
		b.call.PutAudio(held)
	}
	note := ""
	if eos == nil {
		note = " (not measured: duplicate or system-triggered call)"
	}
	b.log.Infof("turn=%d next_line called id=%s nudge=%s eos→tool_call=%sms%s", idx, callID,
		pyBool(nudge), fmtMS(eos), note)
	b.call.Put(call.ToolCall{ID: callID, Nudge: nudge, State: prior})
}

// gate is the output gate: forward only after next_line was called in this turn.
func (b *Bridge) gate(data []byte) {
	b.mu.Lock()
	t := b.turn
	t.hadAudio = true
	if t.lineDueAtStart == nil {
		v := b.linePending != nil
		t.lineDueAtStart = &v
	}
	if !t.approved {
		defer b.mu.Unlock()
		if t.overflow {
			t.droppedBytes += len(data)
			return
		}
		t.held = append(t.held, data...)
		if len(t.held) > AckMaxBytes {
			t.overflow = true
			t.droppedBytes += len(t.held)
			t.held = nil
			b.log.Warnf("gate: turn=%d dropped pre-tool audio over 2 s", t.index)
		}
		return
	}
	start := !t.delivered && !t.ackAudio && b.linePending != nil
	var startInfo struct {
		say      *string
		respMS   *float64
		buffered float64
	}
	if start {
		// The first approved audio of the Brain's line: it starts being spoken in this turn.
		t.delivered = true
		t.said = b.linePending
		b.linePending = nil
		if !b.lineSentAt.IsZero() {
			t.responseToAudioMS = ptrF(float64(b.now().Sub(b.lineSentAt).Microseconds()) / 1000)
		}
		startInfo.say, startInfo.respMS = t.said, t.responseToAudioMS
	}
	t.forwardedBytes += len(data)
	if b.responseSent {
		t.responseSpoken = true
	}
	ack := false
	if !t.delivered && !t.ackAudio {
		// Audio before the line was sent (or after an empty say): Live's acknowledgement.
		t.ackAudio, ack = true, true
	}
	idx := t.index
	b.mu.Unlock()
	if start {
		startInfo.buffered = b.call.AnswerSeconds()
		b.call.ClearAnswer()
		b.log.Infof("turn=%d interviewer starts speaking; answer buffer reset (dropped %.1fs)", idx,
			startInfo.buffered)
		b.call.SetState(call.Saying, "turn", idx)
		b.log.Debugf("gate: turn=%d first audio %sms after the tool response", idx, fmtMS(startInfo.respMS))
		b.call.Put(call.SpeechStarted{Turn: idx}) // the loop commits its decision
	}
	if ack {
		b.log.Debugf("gate: turn=%d acknowledgement audio (line not sent yet)", idx)
	}
	b.call.PutAudio(data)
}

func (b *Bridge) endTurn(interrupted bool) {
	b.mu.Lock()
	t := b.turn
	transcript := strings.TrimSpace(strings.Join(t.outputTranscript, ""))
	delivered := t.delivered
	ackPending := !delivered && t.ackAudio && (b.linePending != nil || !b.responseSent)
	// BUGS.md #8: a turn that began after the line was sent and did not carry it.
	missed := !delivered && !interrupted && b.linePending != nil &&
		(!t.toolCalled && (t.lineDueAtStart == nil || *t.lineDueAtStart))
	offScript := t.hadAudio && !t.approved
	reprompt := false
	if offScript {
		b.OffScriptTurns++
		t.droppedBytes += len(t.held)
		t.held = nil
		if !missed && !interrupted && !b.reprompted {
			b.reprompted, reprompt = true, true
			b.eosOpen = false // the call that follows is system-triggered
		}
	}
	forwardedS := float64(t.forwardedBytes) / OutBytesPerS
	var eos *float64
	if t.eosMeasured {
		eos = t.eosToToolMS
	}
	entry := TurnEntry{
		Turn: t.index, Interrupted: interrupted, OffScript: offScript, EosToToolMS: eos,
		BrainMS: t.brainMS, OffScriptTotal: b.OffScriptTurns, Say: t.said, Heard: transcript,
		ForwardedBytes: t.forwardedBytes, ForwardedS: float64(int(forwardedS*100+0.5)) / 100,
		DroppedBytes: t.droppedBytes, ResponseToAudioMS: t.responseToAudioMS, Delivered: delivered,
		Ack: t.ackAudio,
	}
	b.TurnLog = append(b.TurnLog, entry)
	offTotal, alreadyReprompted := b.OffScriptTurns, b.reprompted && !reprompt
	// Live usually closes the turn that carried the tool call before the response is rendered;
	// the approval then belongs to the next turn. It carries while a line is still due, or
	// while this turn's latest response (an empty say included) has not been rendered yet.
	carry := t.approved && !interrupted && (b.linePending != nil || !t.responseSpoken)
	nxt := &turnState{index: t.index + 1, approved: carry}
	if carry {
		nxt.eosToToolMS = t.eosToToolMS
		nxt.brainMS = t.brainMS
	} else {
		b.toolCallAt = time.Time{}
	}
	b.turn = nxt
	b.mu.Unlock()

	if ackPending {
		b.log.Infof("turn=%d acknowledgement %s ended while the line is pending: state and clock unchanged",
			t.index, pyQuote(transcript))
	}
	if delivered && t.said != nil && forwardedS < 0.1*float64(len(strings.Fields(*t.said))) {
		b.log.Warnf("turn=%d implausibly short audio: %.1fs forwarded for %d words %s (heard %s)", t.index,
			forwardedS, len(strings.Fields(*t.said)), pyQuote(*t.said), pyQuote(transcript))
	}
	if missed {
		b.log.Warnf("turn=%d ended without the pending line (heard %s): line still due", t.index, pyQuote(transcript))
	}
	if offScript {
		b.log.Warnf("off-script: turn=%d audio with no next_line call; discarded", t.index)
		switch {
		case missed:
			b.log.Infof("off-script: turn=%d: the loop re-prompts for the pending line", t.index)
		case reprompt:
			if err := b.send(func(s Session) error { return s.SendText(RepromptText) }); err != nil {
				b.log.Warnf("re-prompt not sent: %v", err)
			}
		case !interrupted && alreadyReprompted:
			b.log.Warnf("off-script: turn=%d already re-prompted; staying silent", t.index)
		}
	}
	intr := ""
	if interrupted {
		intr = " interrupted"
	}
	b.log.Infof("turn=%d eos→tool_call=%sms brain=%sms ack=%d off_script=%d fidelity=- "+
		"forwarded=%.1fs dropped=%.1fs gate=- hold=-ms%s", t.index, fmtMS(t.eosToToolMS), fmtMS(t.brainMS),
		btoi(t.ackAudio), offTotal, forwardedS, float64(t.droppedBytes)/OutBytesPerS, intr)
	b.call.Put(call.TurnComplete{
		OutputTranscript: transcript, Spoke: t.forwardedBytes > 0, Turn: t.index,
		SpokeS: forwardedS, Delivered: delivered, Interrupted: interrupted, MissedLine: missed,
	})
	if t.forwardedBytes > 0 && !interrupted {
		// rtc: PlaybackDone(turn) once this audio has played; the loop ignores it unless this
		// turn carried the line (AMI-29).
		b.call.EndAudioTurn(t.index)
	}
	if carry {
		b.log.Debugf("gate: turn=%d approval carried to turn=%d", t.index, nxt.index)
	}
}

func btoi(v bool) int {
	if v {
		return 1
	}
	return 0
}

// pyBool renders a bool as Python does in the log lines.
func pyBool(v bool) string {
	if v {
		return "True"
	}
	return "False"
}

// pyQuote is Python's %r of a str, for log lines that quoted text with %r.
func pyQuote(s string) string { return call.PyRepr(s) }
