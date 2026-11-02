package interview

import (
	"context"
	"encoding/binary"
	"math"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live/fakelive"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/samples"
)

func init() { logx.Setup(logx.Warn, nil) }

// playSink plays a turn at once: PlaybackDone(turn) right after its marker.
type playSink struct{ c *call.Call }

func (p playSink) Put([]byte)       {}
func (p playSink) EndTurn(turn int) { go p.c.Put(call.PlaybackDone{Turn: turn, HasTurn: true}) }
func (p playSink) Flush()           {}

type hooks struct {
	mu       sync.Mutex
	statuses []string
	reports  int
	c        *call.Call
}

func (h *hooks) OnStatus(_, status string, _ bool) {
	h.mu.Lock()
	h.statuses = append(h.statuses, status)
	h.mu.Unlock()
}
func (h *hooks) OnReport(r call.Msg) {
	h.mu.Lock()
	h.reports++
	h.mu.Unlock()
	h.c.Send(call.Ev("report", "report", r))
}

type run struct {
	c      *call.Call
	events chan call.Msg
	status chan string
	cancel context.CancelFunc
}

func tone(ms int) []byte {
	n := 16 * ms
	b := make([]byte, 2*n)
	for i := 0; i < n; i++ {
		binary.LittleEndian.PutUint16(b[2*i:], uint16(int16(9000*math.Sin(float64(i)/3))))
	}
	return b
}

// startInterview runs the dev-room interview in process; the candidate answers each time the
// state turns to listening (0.3 s of tone, then silence for the fake's VAD) unless silent.
func startInterview(t *testing.T, warn, cancel float64, silent bool) *run {
	t.Helper()
	set := config.Load()
	set.VADSilenceMS, set.MicEnergyThreshold, set.AnswerBufferMaxS, set.VoicePrompt = 100, 0.01, 180, "v3"
	cfg := fakelive.DefaultConfig()
	cfg.Speed, cfg.TextToToolS, cfg.EOSToToolS, cfg.ResponseToAudioS, cfg.ConnectS = 40, 0.01, 0.01, 0.01, 0
	cfg.MinLineS, cfg.VADSilenceMS = 0.5, 100
	voice, err := fakelive.NewVoice("", cfg.ChunkMS)
	if err != nil {
		t.Fatal(err)
	}
	clock, _ := call.NewClock(warn, cancel, nil)
	c := call.New("dev-test", "dev", nil, clock)
	c.SetSink(playSink{c})
	bank, _ := ParseBank(samples.GeneralBankV2, "test")
	brain, _ := NewDevBrain(bank, "Load Tester 1", c.Log("brain"))
	bridge := live.NewBridge(c, set, fakelive.NewConnector(cfg, voice, "gemini-test"))
	ctx, stop := context.WithCancel(context.Background())
	r := &run{c: c, events: make(chan call.Msg, 1024), status: make(chan string, 1), cancel: stop}
	go bridge.Run(ctx)
	answering := make(chan struct{}, 16)
	go func() { // the writer: collect events; answer on `listening`
		for it := range c.Outbox() {
			if m, ok := it.(call.Msg); ok {
				r.events <- m
				if !silent && m.Event() == "state" && m.Get("state") == "listening" {
					answering <- struct{}{}
				}
			}
			c.ItemDone()
		}
	}()
	go func() { // the candidate's mic: room silence, a short answer when invited
		frame := 0
		tick := time.NewTicker(5 * time.Millisecond) // 4x real time is fine for the fake
		defer tick.Stop()
		var speech []byte
		for {
			select {
			case <-ctx.Done():
				return
			case <-answering:
				speech = tone(300)
			case <-tick.C:
			}
			chunk := make([]byte, 640)
			if len(speech) >= 640 {
				copy(chunk, speech[:640])
				speech = speech[640:]
			}
			frame++
			select {
			case c.ToLive <- call.MicChunk{PCM: chunk}:
			default:
			}
		}
	}()
	h := &hooks{c: c}
	go func() { r.status <- NewLoop(c, bridge, brain, h).Run(ctx); stop() }()
	t.Cleanup(stop)
	return r
}

func (r *run) collect(t *testing.T, timeout time.Duration) (string, []call.Msg) {
	t.Helper()
	var status string
	select {
	case status = <-r.status:
	case <-time.After(timeout):
		t.Fatal("the interview did not end")
	}
	r.c.Flush(time.Second)
	var out []call.Msg
	for {
		select {
		case m := <-r.events:
			out = append(out, m)
		default:
			return status, out
		}
	}
}

func kinds(evs []call.Msg) (says, stages []string, order []string) {
	for _, m := range evs {
		switch m.Event() {
		case "say":
			says = append(says, m.Get("kind").(string))
		case "stage":
			stages = append(stages, m.Get("stage").(string))
		}
		if e := m.Event(); e != "progress" && e != "state" {
			order = append(order, e)
		}
	}
	return
}

func TestDevRoomInterviewRunsIntroQuestionsClosingFeedback(t *testing.T) {
	r := startInterview(t, 60, 120, false)
	status, evs := r.collect(t, 20*time.Second)
	if status != "COMPLETE" {
		t.Fatalf("status %s", status)
	}
	says, stages, order := kinds(evs)
	if strings.Join(says, ",") != "greeting,question,question,question,question,closing,feedback" {
		t.Fatalf("say kinds %v", says)
	}
	if strings.Join(stages, ",") != "intro,questions,feedback" {
		t.Fatalf("stages %v", stages)
	}
	n := len(order)
	if order[n-2] != "timings" || order[n-1] != "ended" || evs[len(evs)-1].Get("status") != "COMPLETE" {
		t.Fatalf("the end: %v", order[max(0, n-4):])
	}
	// the greeting uses the first name; the closing too
	for _, m := range evs {
		if m.Event() == "say" && m.Get("kind") == "greeting" &&
			!strings.HasPrefix(m.Get("text").(string), "Hi, Load, thanks for joining.") {
			t.Fatalf("greeting %q", m.Get("text"))
		}
	}
	var lastState string
	var positions []int
	report := false
	for _, m := range evs {
		switch m.Event() {
		case "state":
			lastState = m.Get("state").(string)
		case "progress":
			positions = append(positions, m.Get("position").(int))
		case "report":
			report = true
		case "timings":
			if lastState != "listening" || m.Get("status") != "COMPLETE" || m.Get("decisions") != 5 {
				t.Fatalf("timings after state %s: %v %v", lastState, m.Get("status"), m.Get("decisions"))
			}
		}
	}
	if !report || positions[len(positions)-1] != 4 {
		t.Fatalf("report=%v positions=%v", report, positions)
	}
}

func TestClientEndAbortsWithEndedBeforeTimings(t *testing.T) {
	r := startInterview(t, 60, 120, true)
	time.Sleep(300 * time.Millisecond)
	r.c.Put(call.ClientEnd{})
	status, evs := r.collect(t, 5*time.Second)
	_, _, order := kinds(evs)
	n := len(order)
	if status != "ABORTED" || order[n-2] != "ended" || order[n-1] != "timings" {
		t.Fatalf("status %s, end %v", status, order)
	}
}

func TestSilenceNudgesThenCancels(t *testing.T) {
	r := startInterview(t, 0.3, 1.5, true)
	status, evs := r.collect(t, 10*time.Second)
	says, _, order := kinds(evs)
	warned := false
	for _, e := range order {
		warned = warned || e == "inactivity_warning"
	}
	if status != "CANCELLED" || !warned || says[len(says)-1] != "nudge" {
		t.Fatalf("status %s warned %v says %v", status, warned, says)
	}
}

func TestDevBrainLinesAndNames(t *testing.T) {
	if FirstName("  Dr. Ada  Lovelace ") != "Dr" || FirstName("José-María x") != "José-María" || FirstName("!!") != "" {
		t.Fatal("first names")
	}
	if ValidName("  ") != "" || ValidName(strings.Repeat("a", 61)) != "" || ValidName(" Ann ") != "Ann" || ValidName(3) != "" {
		t.Fatal("valid names")
	}
	if got := Render("Hi{name_clause}, {question_count} questions", "Ann", 4); got != "Hi, Ann, four questions" {
		t.Fatalf("render %q", got)
	}
	if got := Render("Hi{name_clause}.", "", 13); got != "Hi." {
		t.Fatalf("render %q", got)
	}
}

func TestStatsMatchesPython(t *testing.T) {
	s := Stats([]float64{1, 2, 3, 4})
	// statistics.median([1,2,3,4]) = 2.5 → round → 2; p90 index round(0.9*3)=3 → 4; avg 2.5 → 2
	if s.Get("median") != 2 || s.Get("p90") != 4 || s.Get("avg") != 2 || s.Get("max") != 4 || s.Get("n") != 4 {
		t.Fatalf("stats %v", s.Repr())
	}
	if Stats(nil).Get("n") != 0 {
		t.Fatal("empty")
	}
}
