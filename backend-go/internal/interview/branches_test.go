package interview

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/samples"
)

// scriptedBridge records what the loop sends; the test plays Live by putting events.
type scriptedBridge struct {
	connected chan struct{}
	mu        sync.Mutex
	texts     []string
	responses []string
}

func newScriptedBridge() *scriptedBridge {
	b := &scriptedBridge{connected: make(chan struct{})}
	close(b.connected)
	return b
}

func (b *scriptedBridge) Connected() <-chan struct{} { return b.connected }
func (b *scriptedBridge) SendText(text string) error {
	b.mu.Lock()
	b.texts = append(b.texts, text)
	b.mu.Unlock()
	return nil
}
func (b *scriptedBridge) SendToolResponse(_, say string, _ bool) error {
	b.mu.Lock()
	b.responses = append(b.responses, say)
	b.mu.Unlock()
	return nil
}
func (b *scriptedBridge) Close() {}
func (b *scriptedBridge) Snapshot() ([]live.TurnEntry, int, int) {
	return nil, 0, 0
}
func (b *scriptedBridge) sent() ([]string, []string) {
	b.mu.Lock()
	defer b.mu.Unlock()
	return append([]string(nil), b.texts...), append([]string(nil), b.responses...)
}

type loopRun struct {
	t      *testing.T
	c      *call.Call
	bridge *scriptedBridge
	status chan string
	events chan call.Msg
}

func startLoop(t *testing.T, staged bool) *loopRun { return startLoopClock(t, staged, 60, 120) }

func startLoopClock(t *testing.T, staged bool, warn, cancelAt float64) *loopRun {
	t.Helper()
	clock, _ := call.NewClock(warn, cancelAt, nil)
	c := call.New("dev-branch", "dev", nil, clock)
	bank, _ := ParseBank(samples.GeneralBankV2, "test")
	if !staged {
		bank.Intro = nil
		bank.Greeting = "Hi{name_clause}."
	}
	brain, _ := NewDevBrain(bank, "Ann Lee", c.Log("brain"))
	r := &loopRun{t: t, c: c, bridge: newScriptedBridge(), status: make(chan string, 1), events: make(chan call.Msg, 512)}
	go func() {
		for it := range c.Outbox() {
			if m, ok := it.(call.Msg); ok {
				r.events <- m
			}
			c.ItemDone()
		}
	}()
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	go func() { r.status <- NewLoop(c, r.bridge, brain, &hooks{c: c}).Run(ctx) }()
	return r
}

// say waits for the next `say` event and returns it.
func (r *loopRun) say() call.Msg {
	r.t.Helper()
	deadline := time.After(5 * time.Second)
	for {
		select {
		case m := <-r.events:
			if m.Event() == "say" {
				return m
			}
		case <-deadline:
			r.t.Fatal("no say event")
			return nil
		}
	}
}

// speak plays Live speaking the latest line in turn n, through to playback_done.
func (r *loopRun) speak(n int) {
	r.c.SetState(call.Saying, "turn", n)
	r.c.Put(call.SpeechStarted{Turn: n})
	r.c.Put(call.TurnComplete{Turn: n, Spoke: true, SpokeS: 1, Delivered: true})
	r.c.Put(call.PlaybackDone{Turn: n, HasTurn: true})
}

func (r *loopRun) end() string {
	r.t.Helper()
	select {
	case s := <-r.status:
		return s
	case <-time.After(5 * time.Second):
		r.t.Fatal("the loop did not end")
		return ""
	}
}

func TestDuplicateNextLineIsStateDriven(t *testing.T) {
	tests := []struct {
		name          string
		state         call.State
		words         bool
		wantText      string
		wantRedeliver bool
	}{
		{"THINKING: the same line again", call.Thinking, false, "Hi, Ann, thanks", true},
		{"SAYING, nothing heard: an empty say", call.Saying, false, "", true},
		{"SAYING with words: a new answer", call.Saying, true, "Okay. Next question: FAKE FLOW.", false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			r := startLoop(t, true)
			r.c.Put(call.ToolCall{ID: "c1", State: call.Listening})
			first := r.say()
			if first.Get("kind") != "greeting" {
				t.Fatalf("first say %v", first.Repr())
			}
			if tt.words {
				r.c.Put(call.InputTranscript{Text: "I build payment systems", At: time.Now()})
			}
			r.c.Put(call.ToolCall{ID: "c2", State: tt.state})
			second := r.say()
			text, _ := second.Get("text").(string)
			if !strings.HasPrefix(text, tt.wantText) || second.Get("redelivered") != tt.wantRedeliver {
				t.Fatalf("second say %v", second.Repr())
			}
			r.c.Put(call.ClientEnd{})
			if s := r.end(); s != "ABORTED" {
				t.Fatalf("status %s", s)
			}
		})
	}
}

// BUGS.md #8: a turn that ended without the pending line is re-prompted after the grace.
func TestMissedLineIsRepromptedAfterTheGrace(t *testing.T) {
	r := startLoop(t, true)
	r.c.Put(call.ToolCall{ID: "c1", State: call.Listening})
	r.say()
	r.c.Put(call.TurnComplete{Turn: 2, MissedLine: true, OutputTranscript: "<no speech>"})
	deadline := time.After(MissedLineGrace + 3*time.Second)
	for {
		texts, _ := r.bridge.sent()
		if len(texts) >= 2 && texts[1] == live.RepromptText {
			break
		}
		select {
		case <-deadline:
			t.Fatalf("texts %v", texts)
		case <-time.After(20 * time.Millisecond):
		}
	}
	r.c.Put(call.ClientEnd{})
	r.end()
}

// BUGS.md #7: a session that ends after the analysis is COMPLETE.
func TestEndingInTheFeedbackStageAfterTheAnalysisIsComplete(t *testing.T) {
	r := startLoop(t, true)
	r.c.Put(call.ToolCall{ID: "c1", State: call.Listening})
	r.say()
	r.speak(1)
	for i := 0; i < 5; i++ { // intro, then four questions; the last line is the closing
		r.c.Put(call.InputTranscript{Text: "an answer", At: time.Now()})
		r.c.Put(call.ToolCall{ID: "a", State: call.Listening})
		r.say()
		r.speak(3 + 2*i)
	}
	// The closing line was heard: "[feedback ready]" goes to Live; the candidate leaves then.
	deadline := time.After(3 * time.Second)
	for {
		texts, _ := r.bridge.sent()
		if texts[len(texts)-1] == live.FeedbackReadyText {
			break
		}
		select {
		case <-deadline:
			t.Fatalf("texts %v", texts)
		case <-time.After(10 * time.Millisecond):
		}
	}
	r.c.Put(call.SocketClosed{})
	if s := r.end(); s != "COMPLETE" {
		t.Fatalf("status %s", s)
	}
}

func TestLiveErrorFails(t *testing.T) {
	r := startLoop(t, true)
	r.c.Put(call.LiveError{Err: errors.New("refused")})
	if s := r.end(); s != "FAILED" {
		t.Fatalf("status %s", s)
	}
}

func TestUnstagedBankGreetsWithTheFirstQuestion(t *testing.T) {
	r := startLoop(t, false)
	r.c.Put(call.ToolCall{ID: "c1", State: call.Listening})
	m := r.say()
	if text := m.Get("text").(string); !strings.HasPrefix(text, "Hi, Ann. ") || m.Get("kind") != "greeting" {
		t.Fatalf("greeting %v", m.Repr())
	}
	r.c.Put(call.ClientEnd{})
	r.end()
}

func TestBankChecks(t *testing.T) {
	tests := []struct {
		name, raw, want string
	}{
		{"not JSON", `{`, "unexpected end"},
		{"no questions", `{"title":"t","questions":[]}`, "at least one question"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if _, err := ParseBank([]byte(tt.raw), "x"); err == nil || !strings.Contains(err.Error(), tt.want) {
				t.Fatalf("err %v", err)
			}
		})
	}
	if _, err := LoadBank("/nonexistent.json"); err == nil {
		t.Fatal("a missing file is an error")
	}
	if _, err := NewDevBrain(nil, "x", nil); err == nil {
		t.Fatal("a nil bank is an error")
	}
}

func FuzzFirstNameAndRender(f *testing.F) {
	f.Add("Dr. Ada Lovelace")
	f.Add("  ")
	f.Add("José-María {name_clause}")
	f.Fuzz(func(t *testing.T, name string) {
		first := FirstName(name)
		if strings.ContainsAny(first, " \t\n") || len([]rune(first)) > 40 {
			t.Fatalf("FirstName(%q) = %q", name, first)
		}
		out := Render("Hi{name_clause}, {question_count} questions", first, 4)
		if !strings.HasSuffix(out, "four questions") {
			t.Fatalf("Render = %q", out)
		}
	})
}

// next waits for the next event of a kind.
func (r *loopRun) next(event string) call.Msg {
	r.t.Helper()
	deadline := time.After(5 * time.Second)
	for {
		select {
		case m := <-r.events:
			if m.Event() == event {
				return m
			}
		case <-deadline:
			r.t.Fatalf("no %s event", event)
			return nil
		}
	}
}

func TestPlaybackDoneBranches(t *testing.T) {
	r := startLoop(t, true)
	r.c.Put(call.ToolCall{ID: "c1", State: call.Listening})
	r.say()
	// While the line is pending: a server-side playback_done for another turn is an ack's.
	r.c.Put(call.PlaybackDone{Turn: 0, HasTurn: true})
	r.c.SetState(call.Saying, "turn", 1)
	r.c.Put(call.SpeechStarted{Turn: 1})
	// A client's playback_done before the line's turn ended is deferred to its end.
	r.c.Put(call.PlaybackDone{})
	r.c.Put(call.TurnComplete{Turn: 1, Spoke: true, SpokeS: 2, Delivered: true})
	for st := r.next("state"); st.Get("state") != "listening"; st = r.next("state") {
	} // the deferred playback_done applied at the turn's end: LISTENING
	// A second playback_done while the clock runs is a duplicate; an earlier turn's is ignored.
	r.c.Put(call.PlaybackDone{Turn: 1, HasTurn: true})
	r.c.Put(call.PlaybackDone{Turn: 0, HasTurn: true})
	r.c.Put(call.TurnComplete{Turn: 2, Spoke: true, OutputTranscript: "Thanks."}) // an ack turn
	r.c.Put(call.ClientEnd{})
	if s := r.end(); s != "ABORTED" {
		t.Fatalf("status %s", s)
	}
}

// e2e bug 3: a nudge Live never spoke must not swallow the answer that followed it.
func TestUnspokenNudgeIsDroppedWhenTheCandidateSpeaks(t *testing.T) {
	r := startLoopClock(t, true, 0.2, 5)
	r.c.Put(call.ToolCall{ID: "c1", State: call.Listening})
	r.say()
	r.speak(1)
	if w := r.next("inactivity_warning"); w.Get("seconds_left") == nil {
		t.Fatalf("warning %v", w.Repr())
	}
	r.c.Put(call.ToolCall{ID: "n1", Nudge: true, State: call.Listening})
	if m := r.say(); m.Get("kind") != "nudge" || m.Get("text") != NudgeLine {
		t.Fatalf("nudge %v", m.Repr())
	}
	r.c.Put(call.InputTranscript{Text: "sorry, I was thinking", At: time.Now()})
	r.c.Put(call.ToolCall{ID: "c2", State: call.Thinking})
	if m := r.say(); m.Get("kind") != "question" || m.Get("redelivered") != false {
		t.Fatalf("after the nudge %v", m.Repr())
	}
	texts, _ := r.bridge.sent()
	if texts[1] != live.SilentText {
		t.Fatalf("texts %v", texts)
	}
	r.c.Put(call.ClientEnd{})
	r.end()
}
