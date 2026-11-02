package live

import (
	"context"
	"errors"
	"io"
	"strings"
	"sync"
	"testing"
	"time"

	"google.golang.org/genai"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
)

// scripted is an in-memory Live session (backend/tests/fakes/live.py FakeLiveSession).
type scripted struct {
	in        chan *genai.LiveServerMessage
	mu        sync.Mutex
	audio     [][]byte
	ends      int
	texts     []string
	responses []*genai.FunctionResponse
	closed    chan struct{}
	once      sync.Once
}

func newScripted() *scripted {
	return &scripted{in: make(chan *genai.LiveServerMessage, 256), closed: make(chan struct{})}
}

func (s *scripted) SendAudio(p []byte) error {
	s.mu.Lock()
	s.audio = append(s.audio, p)
	s.mu.Unlock()
	return nil
}
func (s *scripted) SendAudioStreamEnd() error { s.mu.Lock(); s.ends++; s.mu.Unlock(); return nil }
func (s *scripted) SendText(t string) error {
	s.mu.Lock()
	s.texts = append(s.texts, t)
	s.mu.Unlock()
	return nil
}
func (s *scripted) SendToolResponse(r *genai.FunctionResponse) error {
	s.mu.Lock()
	s.responses = append(s.responses, r)
	s.mu.Unlock()
	return nil
}
func (s *scripted) Receive() (*genai.LiveServerMessage, error) {
	select {
	case m := <-s.in:
		return m, nil
	case <-s.closed:
		return nil, io.EOF
	}
}
func (s *scripted) Close() error { s.once.Do(func() { close(s.closed) }); return nil }

func (s *scripted) sentTexts() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.texts...)
}

func audioMsg(seconds float64) *genai.LiveServerMessage {
	data := make([]byte, int(seconds*OutBytesPerS))
	for i := range data {
		data[i] = 1
	}
	return &genai.LiveServerMessage{ServerContent: &genai.LiveServerContent{
		ModelTurn: &genai.Content{Parts: []*genai.Part{{InlineData: &genai.Blob{Data: data}}}},
	}}
}

func toolCallMsg(id string) *genai.LiveServerMessage {
	return &genai.LiveServerMessage{ToolCall: &genai.LiveServerToolCall{
		FunctionCalls: []*genai.FunctionCall{{ID: id, Name: ToolName}},
	}}
}

func turnComplete() *genai.LiveServerMessage {
	return &genai.LiveServerMessage{ServerContent: &genai.LiveServerContent{TurnComplete: true}}
}

func interruptedMsg() *genai.LiveServerMessage {
	return &genai.LiveServerMessage{ServerContent: &genai.LiveServerContent{Interrupted: true}}
}

func inTx(text string) *genai.LiveServerMessage {
	return &genai.LiveServerMessage{ServerContent: &genai.LiveServerContent{
		InputTranscription: &genai.Transcription{Text: text},
	}}
}

func outTx(text string) *genai.LiveServerMessage {
	return &genai.LiveServerMessage{ServerContent: &genai.LiveServerContent{
		OutputTranscription: &genai.Transcription{Text: text},
	}}
}

// sink records what the bridge forwards to the outbound track.
type sink struct {
	mu      sync.Mutex
	bytes   int
	turns   []int
	flushes int
}

func (k *sink) Put(p []byte)     { k.mu.Lock(); k.bytes += len(p); k.mu.Unlock() }
func (k *sink) EndTurn(turn int) { k.mu.Lock(); k.turns = append(k.turns, turn); k.mu.Unlock() }
func (k *sink) Flush()           { k.mu.Lock(); k.flushes++; k.mu.Unlock() }
func (k *sink) get() (int, []int, int) {
	k.mu.Lock()
	defer k.mu.Unlock()
	return k.bytes, append([]int(nil), k.turns...), k.flushes
}

type harness struct {
	t      *testing.T
	call   *call.Call
	sess   *scripted
	sink   *sink
	bridge *Bridge
	cancel context.CancelFunc
	done   chan struct{}
}

func testSettings() config.Settings {
	s := config.Load()
	s.MicEnergyThreshold, s.AnswerBufferMaxS, s.VADSilenceMS, s.VoicePrompt = 0.01, 180, 2000, "v3"
	return s
}

func start(t *testing.T) *harness {
	t.Helper()
	clock, _ := call.NewClock(60, 120, nil)
	c := call.New("i1", "u1", nil, clock)
	k := &sink{}
	c.SetSink(k)
	sess := newScripted()
	b := NewBridge(c, testSettings(), func(context.Context, *genai.LiveConnectConfig) (Session, error) {
		return sess, nil
	})
	ctx, cancel := context.WithCancel(context.Background())
	h := &harness{t: t, call: c, sess: sess, sink: k, bridge: b, cancel: cancel, done: make(chan struct{})}
	go func() { defer close(h.done); b.Run(ctx) }()
	select {
	case <-b.Connected():
	case <-time.After(time.Second):
		t.Fatal("bridge did not connect")
	}
	t.Cleanup(func() { b.Close(); cancel(); <-h.done })
	return h
}

func (h *harness) feed(msgs ...*genai.LiveServerMessage) {
	for _, m := range msgs {
		h.sess.in <- m
	}
}

// next waits for the next inbox event of type T, skipping others.
func next[T call.Event](h *harness) T {
	h.t.Helper()
	deadline := time.After(2 * time.Second)
	for {
		select {
		case ev := <-h.call.Inbox:
			if v, ok := ev.(T); ok {
				return v
			}
		case <-deadline:
			var zero T
			h.t.Fatalf("no %T event", zero)
			return zero
		}
	}
}

func (h *harness) events() []call.Msg {
	var out []call.Msg
	for {
		select {
		case it := <-h.call.Outbox():
			h.call.ItemDone()
			if m, ok := it.(call.Msg); ok {
				out = append(out, m)
			}
		default:
			return out
		}
	}
}

func eventually(t *testing.T, cond func() bool) {
	t.Helper()
	for i := 0; i < 200; i++ {
		if cond() {
			return
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("condition not reached")
}

func TestBuildConfigMatchesDocument(t *testing.T) {
	s := testSettings()
	cfg := BuildConfig(s, "", "")
	aad := cfg.RealtimeInputConfig.AutomaticActivityDetection
	decl := cfg.Tools[0].FunctionDeclarations[0]
	if cfg.ResponseModalities[0] != genai.ModalityAudio || cfg.InputAudioTranscription == nil ||
		cfg.OutputAudioTranscription == nil || cfg.SessionResumption.Handle != "" ||
		cfg.ContextWindowCompression.SlidingWindow == nil ||
		aad.EndOfSpeechSensitivity != genai.EndSensitivityLow || *aad.SilenceDurationMs != 2000 ||
		*aad.PrefixPaddingMs != 300 || decl.Name != "next_line" || decl.Behavior != genai.BehaviorNonBlocking ||
		decl.Description != "Get the exact line to say next. Call before every reply." {
		t.Fatalf("config %+v", cfg)
	}
	if got := cfg.SystemInstruction.Parts[0].Text; got[:15] != "# Who you are\nY" || cfg.SystemInstruction.Role != "user" {
		t.Fatalf("system instruction %q", got)
	}
	if BuildConfig(s, "h1", "").SessionResumption.Handle != "h1" {
		t.Fatal("handle on reconnect")
	}
	s.NextLineBlocking = true
	if BuildConfig(s, "", "").Tools[0].FunctionDeclarations[0].Behavior != "" {
		t.Fatal("blocking fallback drops behavior")
	}
	r := NextLineResponse("c1", "Hi", false, false)
	if r.Scheduling != genai.FunctionResponseSchedulingWhenIdle || r.Response["say"] != "Hi" || r.Response["end"] != false {
		t.Fatalf("response %+v", r)
	}
	if NextLineResponse("c1", "", true, true).Scheduling != "" {
		t.Fatal("blocking: no scheduling")
	}
}

func TestMicAudioBeforeBeginIsDiscardedThenSentAndBuffered(t *testing.T) {
	h := start(t)
	h.call.ToLive <- call.MicChunk{PCM: make([]byte, 640)}
	time.Sleep(50 * time.Millisecond)
	if h.call.AnswerSeconds() != 0 {
		t.Fatal("pre-Begin audio is not part of any answer")
	}
	_ = h.bridge.SendText(BeginText)
	h.call.ToLive <- call.MicChunk{PCM: make([]byte, 640)}
	eventually(t, func() bool { h.sess.mu.Lock(); defer h.sess.mu.Unlock(); return len(h.sess.audio) == 1 })
	if h.call.AnswerSeconds() != 0.02 {
		t.Fatalf("buffered %v s", h.call.AnswerSeconds())
	}
}

func TestOffScriptTurnAudioDroppedAndRepromptedOnce(t *testing.T) {
	h := start(t)
	h.feed(audioMsg(1.0), turnComplete())
	tc := next[call.TurnComplete](h)
	if tc.Spoke {
		t.Fatal("off-script audio is not forwarded")
	}
	eventually(t, func() bool { return len(h.sess.sentTexts()) == 1 })
	if h.sess.sentTexts()[0] != RepromptText {
		t.Fatalf("texts %v", h.sess.sentTexts())
	}
	h.feed(audioMsg(0.5), turnComplete())
	next[call.TurnComplete](h)
	time.Sleep(30 * time.Millisecond)
	if n := len(h.sess.sentTexts()); n != 1 {
		t.Fatalf("re-prompted %d times in one candidate turn", n)
	}
	if b, _, _ := h.sink.get(); b != 0 {
		t.Fatalf("forwarded %d bytes", b)
	}
	turns, off, _ := h.bridge.Snapshot()
	if off != 2 || !turns[0].OffScript {
		t.Fatalf("off-script count %d", off)
	}
}

func TestAckUnderTwoSecondsPassesOnceToolIsCalled(t *testing.T) {
	h := start(t)
	h.feed(audioMsg(1.0), toolCallMsg("c1"))
	ev := next[call.ToolCall](h)
	if ev.ID != "c1" || ev.State != call.Listening {
		t.Fatalf("tool call %+v", ev)
	}
	eventually(t, func() bool { b, _, _ := h.sink.get(); return b == OutBytesPerS })
	if h.call.State() != call.Thinking {
		t.Fatal("an acknowledgement keeps THINKING")
	}
}

func TestPreToolAudioOverTwoSecondsIsDropped(t *testing.T) {
	h := start(t)
	h.feed(audioMsg(2.5), toolCallMsg("c1"))
	next[call.ToolCall](h)
	time.Sleep(20 * time.Millisecond)
	if b, _, _ := h.sink.get(); b != 0 {
		t.Fatalf("forwarded %d bytes", b)
	}
}

func TestLineTurnThinkingSayingAndPlaybackMarker(t *testing.T) {
	h := start(t)
	h.feed(toolCallMsg("c1"), turnComplete())
	next[call.ToolCall](h)
	next[call.TurnComplete](h)
	_ = h.bridge.SendToolResponse("c1", "Tell me about a challenge you faced.", false)
	h.feed(outTx("Tell me about"), audioMsg(1.0), outTx(" a challenge you faced."), audioMsg(1.0), turnComplete())
	ss := next[call.SpeechStarted](h)
	tc := next[call.TurnComplete](h)
	if ss.Turn != 1 || !tc.Delivered || tc.Turn != 1 || tc.SpokeS != 2.0 ||
		tc.OutputTranscript != "Tell me about a challenge you faced." {
		t.Fatalf("speech %+v turn %+v", ss, tc)
	}
	_, turns, _ := h.sink.get()
	if len(turns) != 1 || turns[0] != 1 {
		t.Fatalf("markers %v", turns)
	}
	var states []string
	for _, m := range h.events() {
		if m.Event() == "state" {
			states = append(states, m.Get("state").(string))
		}
	}
	if len(states) != 2 || states[0] != "thinking" || states[1] != "saying" {
		t.Fatalf("states %v", states)
	}
	log, _, _ := h.bridge.Snapshot()
	if len(log) != 2 || log[1].BrainMS == nil || log[1].ResponseToAudioMS == nil || *log[1].Say != "Tell me about a challenge you faced." {
		t.Fatalf("turn log %+v", log)
	}
}

func TestInterruptedFlushesBrowserAndEndsTurn(t *testing.T) {
	h := start(t)
	h.feed(toolCallMsg("c1"), turnComplete())
	next[call.ToolCall](h)
	next[call.TurnComplete](h)
	_ = h.bridge.SendToolResponse("c1", "Hello there candidate.", false)
	h.feed(audioMsg(0.5), interruptedMsg())
	tc := next[call.TurnComplete](h)
	_, turns, flushes := h.sink.get()
	if !tc.Interrupted || flushes != 1 || len(turns) != 0 || h.call.State() != call.Listening {
		t.Fatalf("turn %+v flushes %d markers %v", tc, flushes, turns)
	}
	found := false
	for _, m := range h.events() {
		found = found || m.Event() == "interrupted"
	}
	if !found {
		t.Fatal("no interrupted event")
	}
}

func TestInterruptedTurnWithoutForwardedAudioDoesNotFlush(t *testing.T) {
	h := start(t)
	h.feed(audioMsg(0.5), interruptedMsg())
	next[call.TurnComplete](h)
	if _, _, f := h.sink.get(); f != 0 {
		t.Fatal("nothing of this turn reached the browser: no flush")
	}
}

func TestInputTranscriptionForwardedAndClearsCarriedApproval(t *testing.T) {
	h := start(t)
	h.feed(toolCallMsg("c1"), turnComplete())
	next[call.ToolCall](h)
	next[call.TurnComplete](h) // approval carries into turn 1 (no response yet)
	h.feed(inTx("I worked on payments"))
	it := next[call.InputTranscript](h)
	if it.Text != "I worked on payments" || it.At.IsZero() {
		t.Fatalf("transcript %+v", it)
	}
	h.feed(audioMsg(0.5), turnComplete())
	tc := next[call.TurnComplete](h)
	if tc.Spoke {
		t.Fatal("carried approval must not outlive the candidate's next answer")
	}
}

func TestNudgeFlagRidesOnNextToolCall(t *testing.T) {
	h := start(t)
	_ = h.bridge.SendText(SilentText)
	h.feed(toolCallMsg("n1"))
	if ev := next[call.ToolCall](h); !ev.Nudge {
		t.Fatal("nudge flag")
	}
	h.feed(turnComplete(), toolCallMsg("c2"))
	if ev := next[call.ToolCall](h); ev.Nudge {
		t.Fatal("the flag is for one call")
	}
}

func TestEosToToolCallIsMeasuredOncePerUtterance(t *testing.T) {
	h := start(t)
	h.feed(inTx("answer"))
	next[call.InputTranscript](h)
	time.Sleep(20 * time.Millisecond)
	h.feed(toolCallMsg("c1"), turnComplete())
	next[call.TurnComplete](h)
	log, _, _ := h.bridge.Snapshot()
	if log[0].EosToToolMS == nil || *log[0].EosToToolMS < 15 {
		t.Fatalf("eos→tool_call %+v", log[0].EosToToolMS)
	}
}

func TestResumptionHandleStoredAndUsedOnReconnect(t *testing.T) {
	clock, _ := call.NewClock(60, 120, nil)
	c := call.New("i1", "u1", nil, clock)
	var mu sync.Mutex
	var handles []string
	first := newScripted()
	n := 0
	b := NewBridge(c, testSettings(), func(_ context.Context, cfg *genai.LiveConnectConfig) (Session, error) {
		mu.Lock()
		defer mu.Unlock()
		handles = append(handles, cfg.SessionResumption.Handle)
		n++
		if n == 1 {
			return first, nil
		}
		return newScripted(), nil
	})
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { defer close(done); b.Run(ctx) }()
	first.in <- &genai.LiveServerMessage{SessionResumptionUpdate: &genai.LiveServerSessionResumptionUpdate{
		NewHandle: "h-1", Resumable: true}}
	time.Sleep(20 * time.Millisecond)
	_ = first.Close() // the connection drops
	eventually(t, func() bool { mu.Lock(); defer mu.Unlock(); return len(handles) == 2 })
	b.Close()
	cancel()
	<-done
	if handles[0] != "" || handles[1] != "h-1" {
		t.Fatalf("handles %v", handles)
	}
}

func TestConnectionFailureWithoutHandleReportsLiveError(t *testing.T) {
	clock, _ := call.NewClock(60, 120, nil)
	c := call.New("i1", "u1", nil, clock)
	b := NewBridge(c, testSettings(), func(context.Context, *genai.LiveConnectConfig) (Session, error) {
		return nil, errors.New("refused")
	})
	go b.Run(context.Background())
	select {
	case ev := <-c.Inbox:
		if le, ok := ev.(call.LiveError); !ok || le.Err.Error() != "refused" {
			t.Fatalf("event %#v", ev)
		}
	case <-time.After(time.Second):
		t.Fatal("no LiveError")
	}
}

func TestDoneAnsweringSendsAudioStreamEnd(t *testing.T) {
	h := start(t)
	_ = h.bridge.SendText(BeginText)
	h.call.ToLive <- call.MicChunk{EndOfAnswer: true}
	eventually(t, func() bool { h.sess.mu.Lock(); defer h.sess.mu.Unlock(); return h.sess.ends == 1 })
}

func TestVoicePromptVersions(t *testing.T) {
	tests := []struct {
		version, persona, wantPrefix, wantIn string
	}{
		{"v1", "", "You are the voice of a job interviewer", `"Begin." or "[silent 60s]"`},
		{"V2", "", "You are the voice of a job interviewer", `"[feedback ready]"`},
		{"v3", "", "# Who you are\n" + DefaultPersona, "# Your task now\nYou are the voice of this interviewer"},
		{"v3", "  A   warm\nrecruiter.  ", "# Who you are\nA warm recruiter.\n", precedence},
		{"unknown", "", "You are the voice of a job interviewer", "Rules:"},
	}
	for _, tt := range tests {
		t.Run(tt.version+"/"+tt.persona, func(t *testing.T) {
			got := VoicePrompt(tt.version, tt.persona)
			if !strings.HasPrefix(got, tt.wantPrefix) || !strings.Contains(got, tt.wantIn) {
				t.Fatalf("prompt %q", got)
			}
		})
	}
	if long := PersonaText(strings.Repeat("é", personaMax+10)); len([]rune(long)) != personaMax {
		t.Fatalf("persona cap: %d runes", len([]rune(long)))
	}
}
