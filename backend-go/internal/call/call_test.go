package call

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"math"
	"testing"
	"time"
)

type fakeTime struct{ t time.Time }

func (f *fakeTime) now() time.Time  { return f.t }
func (f *fakeTime) add(sec float64) { f.t = f.t.Add(time.Duration(sec * float64(time.Second))) }
func newFake() *fakeTime            { return &fakeTime{t: time.Unix(1000, 0)} }
func approx(a, b float64) bool      { return math.Abs(a-b) < 1e-9 }
func left(c *InactivityClock) (float64, bool) {
	d, ok := c.TimeLeft()
	return d.Seconds(), ok
}

// Ported from backend/tests/test_call.py (the inactivity clock).
func TestClockNotRunningUntilStarted(t *testing.T) {
	ft := newFake()
	c, _ := NewClock(60, 120, ft.now)
	ft.add(500)
	if _, ok := c.TimeLeft(); ok || c.Elapsed() != 0 || c.Running() {
		t.Fatal("clock should be idle until started")
	}
}

func TestClockStartThenWarnDeadline(t *testing.T) {
	ft := newFake()
	c, _ := NewClock(60, 120, ft.now)
	c.Start()
	ft.add(20)
	if l, ok := left(c); !ok || !approx(l, 40) {
		t.Fatalf("time left = %v %v, want 40", l, ok)
	}
}

func TestClockPauseFreezesElapsed(t *testing.T) {
	ft := newFake()
	c, _ := NewClock(60, 120, ft.now)
	c.Start()
	ft.add(10)
	c.Pause()
	ft.add(100)
	if !approx(c.Elapsed(), 10) {
		t.Fatalf("elapsed = %v", c.Elapsed())
	}
	if _, ok := c.TimeLeft(); ok {
		t.Fatal("paused clock has no deadline")
	}
	c.Start()
	ft.add(5)
	if !approx(c.Elapsed(), 15) {
		t.Fatalf("elapsed after resume = %v", c.Elapsed())
	}
}

func TestClockResetGoesBackToZeroAndKeepsRunning(t *testing.T) {
	ft := newFake()
	c, _ := NewClock(60, 120, ft.now)
	c.Start()
	ft.add(50)
	c.Reset()
	if !approx(c.Elapsed(), 0) || !c.Running() {
		t.Fatal("reset should zero and keep running")
	}
	ft.add(10)
	if l, _ := left(c); !approx(l, 50) {
		t.Fatalf("time left = %v", l)
	}
}

func TestClockCancelIsTotalNotAfterNudge(t *testing.T) {
	ft := newFake()
	c, _ := NewClock(60, 120, ft.now)
	c.Start()
	ft.add(60)
	c.SetNudged(true)
	if l, _ := left(c); !approx(l, 60) {
		t.Fatalf("after the nudge the cancel deadline is total: %v", l)
	}
	if !approx(c.SecondsToCancel(), 60) {
		t.Fatalf("seconds to cancel = %v", c.SecondsToCancel())
	}
}

func TestClockNudgeClearedByReset(t *testing.T) {
	ft := newFake()
	c, _ := NewClock(60, 120, ft.now)
	c.Start()
	c.SetNudged(true)
	c.Reset()
	if c.IsNudged() {
		t.Fatal("reset clears the nudge")
	}
}

func TestClockInvalidThresholds(t *testing.T) {
	for _, p := range [][2]float64{{0, 10}, {10, 10}, {20, 10}} {
		if _, err := NewClock(p[0], p[1], nil); err == nil {
			t.Fatalf("NewClock(%v) should fail", p)
		}
	}
}

// Ported from test_cpu_paths.py: pcm16_rms is the exact mean square.
func TestRMS16(t *testing.T) {
	old := func(b []byte) float64 {
		n := len(b) / 2
		if n == 0 {
			return 0
		}
		var s float64
		for i := 0; i < n; i++ {
			v := float64(int16(binary.LittleEndian.Uint16(b[2*i:])))
			s += v * v
		}
		return math.Sqrt(s/float64(n)) / 32768
	}
	loud := make([]byte, 640)
	for i := 0; i < 320; i++ {
		binary.LittleEndian.PutUint16(loud[2*i:], 0x8000)
	}
	ramp := make([]byte, 1280)
	for i := range ramp {
		ramp[i] = byte(i)
	}
	for _, chunk := range [][]byte{nil, {1}, loud, ramp} {
		if got, want := RMS16(chunk), old(chunk); got != want {
			t.Fatalf("RMS16 = %v, want %v", got, want)
		}
	}
	if RMS16(loud) != 1 {
		t.Fatalf("full-scale negative RMS = %v", RMS16(loud))
	}
}

func newCall() *Call {
	c, _ := NewClock(60, 120, nil)
	return New("i1", "u1", nil, c)
}

func setState(c *Call, s State) { c.mu.Lock(); c.state = s; c.mu.Unlock() }

// test_cpu_paths.py: the per-second mic line carries frame sizes and every state seen.
func TestMicLineCarriesFrameSizesAndEveryStateSeen(t *testing.T) {
	c := newCall()
	var lines []string
	for i := 0; i < 51; i++ {
		if i >= 30 {
			setState(c, Saying)
		} else {
			setState(c, Listening)
		}
		n := 640
		if i == 0 {
			n = 608
		}
		if l := c.MicReceived(n); l != "" {
			lines = append(lines, l)
		}
	}
	want := "got the audio from FE: 51 frames, 32608 bytes (608-640 per frame) state=listening→saying"
	if len(lines) != 1 || lines[0] != want {
		t.Fatalf("lines = %q", lines)
	}
	for i := 0; i < 50; i++ {
		if l := c.MicReceived(640); l != "" {
			lines = append(lines, l)
		}
	}
	if lines[1] != "got the audio from FE: 50 frames, 32000 bytes (640 per frame) state=saying" {
		t.Fatalf("second line = %q", lines[1])
	}
}

// test_cpu_paths.py: the per-second Live line carries chunks and the level.
func TestLiveLineCarriesChunksAndTheLevel(t *testing.T) {
	c := newCall()
	c.answer = make([]byte, 32000-640*50) // the 50 chunks below bring it to 1.0 s
	var line string
	now := time.Now()
	for i := 0; i < 50; i++ {
		rms := 0.3
		if i < 25 {
			rms = 0.1
		}
		_, _, l, _ := c.MicToLive(make([]byte, 640), rms, 0, 1<<30, now)
		if l != "" {
			line = l
		}
	}
	mean := math.Sqrt((25*0.01 + 25*0.09) / 50)
	want := fmt.Sprintf("process user audio: 1.0s → Live (50 chunks), buffer=1.0s state=listening "+
		"rms mean=%.3f max=0.300", mean)
	if line != want {
		t.Fatalf("line = %q\nwant  %q", line, want)
	}
	if c.liveChunks != 0 || c.liveRMSMax != 0 {
		t.Fatal("counters reset after the line")
	}
}

// test_live_session.py: mic energy gives rate-limited MicActivity, never while SAYING.
func TestMicActivityRateLimitedAndNotWhileSaying(t *testing.T) {
	c := newCall()
	t0 := time.Unix(100, 0)
	chunk := make([]byte, 640)
	_, a1, _, _ := c.MicToLive(chunk, 0.05, 0.01, 1<<30, t0)
	_, a2, _, _ := c.MicToLive(chunk, 0.05, 0.01, 1<<30, t0.Add(500*time.Millisecond))
	_, a3, _, _ := c.MicToLive(chunk, 0.05, 0.01, 1<<30, t0.Add(1100*time.Millisecond))
	_, quiet, _, _ := c.MicToLive(chunk, 0.001, 0.01, 1<<30, t0.Add(5*time.Second))
	if a1 != 0.05 || a2 != -1 || a3 != 0.05 || quiet != -1 {
		t.Fatalf("activity = %v %v %v %v", a1, a2, a3, quiet)
	}
	setState(c, Saying)
	if _, a, _, _ := c.MicToLive(chunk, 0.5, 0.01, 1<<30, t0.Add(10*time.Second)); a != -1 {
		t.Fatal("no activity while SAYING (it would be echo)")
	}
	setState(c, Listening)
	if _, a, _, _ := c.MicToLive(chunk, 0.5, 0, 1<<30, t0.Add(20*time.Second)); a != -1 {
		t.Fatal("threshold 0 disables the detector")
	}
}

// test_live_session.py: the answer buffer is capped and warns once per episode.
func TestAnswerBufferIsCapped(t *testing.T) {
	c := newCall()
	warned := 0
	for i := 0; i < 10; i++ {
		chunk := make([]byte, 640)
		chunk[0] = byte(i)
		if over, _, _, _ := c.MicToLive(chunk, 0, 0, 1280, time.Now()); over {
			warned++
		}
	}
	got := c.PeekAnswer()
	if len(got) != 1280 || got[0] != 8 || got[640] != 9 || warned != 1 {
		t.Fatalf("len=%d first=%d warned=%d", len(got), got[0], warned)
	}
	c.ClearAnswer()
	if c.AnswerSeconds() != 0 {
		t.Fatal("cleared")
	}
}

func TestEchoWarnsOncePerSayingTurn(t *testing.T) {
	c := newCall()
	c.SetState(Saying)
	echoes := 0
	for i := 0; i < 120; i++ {
		c.MicReceived(640)
		if _, _, _, e := c.MicToLive(make([]byte, 640), 0, 0, 1<<30, time.Now()); e {
			echoes++
		}
	}
	if echoes != 1 {
		t.Fatalf("echo warnings = %d", echoes)
	}
}

func TestSetStateQueuesEventOnlyOnChange(t *testing.T) {
	c := newCall()
	c.SetState(Listening)
	c.SetState(Thinking, "reason", "next_line")
	c.SetState(Thinking)
	if n := len(c.toClient); n != 1 {
		t.Fatalf("queued %d events", n)
	}
	b, _ := json.Marshal((<-c.toClient).(Msg))
	if string(b) != `{"event":"state","state":"thinking"}` {
		t.Fatalf("event = %s", b)
	}
}

func TestMsgKeepsKeyOrderAndRepr(t *testing.T) {
	m := Ev("say", "text", "That's <all>", "kind", "closing", "redelivered", false)
	b, _ := Encode(m)
	if string(b) != `{"event":"say","text":"That's <all>","kind":"closing","redelivered":false}` {
		t.Fatalf("json = %s", b)
	}
	want := `{'event': 'say', 'text': "That's <all>", 'kind': 'closing', 'redelivered': False}`
	if m.Repr() != want {
		t.Fatalf("repr = %s", m.Repr())
	}
	if PyRepr(1.0) != "1.0" || PyRepr(nil) != "None" || PyRepr("a'b\"c") != `'a\'b"c'` {
		t.Fatalf("repr of scalars: %s %s %s", PyRepr(1.0), PyRepr(nil), PyRepr("a'b\"c"))
	}
}

func TestCandidateTypes(t *testing.T) {
	sdp := "v=0\r\na=candidate:1 1 udp 2130706431 10.0.0.1 5000 typ host\r\n" +
		"a=candidate:2 1 udp 1694498815 1.2.3.4 5001 typ srflx raddr 10.0.0.1 rport 5000\r\n" +
		"a=candidate:3 1 udp 2130706431 10.0.0.2 5002 typ host\r\na=other\r\n"
	got := CandidateTypes(sdp)
	if got["host"] != 2 || got["srflx"] != 1 || len(got) != 2 {
		t.Fatalf("types = %v", got)
	}
	if FmtTypes(got) != "host=2 srflx=1" || FmtTypes(nil) != "none" {
		t.Fatalf("fmt = %s", FmtTypes(got))
	}
}

func TestConnSummaryShape(t *testing.T) {
	c := NewConnInfo()
	c.MarkOffer()
	c.Update(func(ci *ConnInfo) { ci.AnswerMS = 12; ci.LocalCandidates = map[string]int{"host": 2} })
	b, _ := json.Marshal(c.Summary("x.client.log", false))
	var m map[string]any
	if err := json.Unmarshal(b, &m); err != nil {
		t.Fatal(err)
	}
	rtc := m["rtc"].(map[string]any)
	if rtc["answer_ms"].(float64) != 12 || rtc["ice_connected_ms"] != nil || m["log_file"] != "x.client.log" {
		t.Fatalf("summary = %s", b)
	}
}
