package call

import (
	"encoding/binary"
	"strings"
	"testing"
	"time"
)

func TestPyRepr(t *testing.T) {
	tests := []struct {
		name string
		in   any
		want string
	}{
		{"none", nil, "None"},
		{"true", true, "True"},
		{"false", false, "False"},
		{"int", 4, "4"},
		{"int64", int64(-7), "-7"},
		{"whole float", 1.0, "1.0"},
		{"float", 0.25, "0.25"},
		{"plain string", "abc", "'abc'"},
		{"single quote inside", "That's", `"That's"`},
		{"both quotes", `a'b"c`, `'a\'b"c'`},
		{"escapes", "a\\b\nc\td\re", `'a\\b\nc\td\re'`},
		{"nested event", Ev("state", "state", "saying"), "{'event': 'state', 'state': 'saying'}"},
		{"other types", []int{1}, "[1]"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := PyRepr(tt.in); got != tt.want {
				t.Fatalf("PyRepr(%#v) = %s, want %s", tt.in, got, tt.want)
			}
		})
	}
}

func TestMsgGetAndEvent(t *testing.T) {
	m := Ev("progress", "position", 1, "total", 4)
	if m.Event() != "progress" || m.Get("total") != 4 || m.Get("missing") != nil || (Msg{}).Event() != "" {
		t.Fatalf("msg %v", m.Repr())
	}
}

// Every send that could block selects on the session's end (no goroutine outlives it).
func TestSendsReturnAfterEnd(t *testing.T) {
	c := newCall()
	for i := 0; i < cap(c.Inbox); i++ {
		c.Put(ClientEnd{})
	}
	for i := 0; i < cap(c.ToLive); i++ {
		c.PutMic(MicChunk{})
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		c.Put(SocketClosed{}) // blocks on the full inbox until End
		if c.PutMic(MicChunk{PCM: []byte{1}}) {
			t.Error("PutMic after End reports success")
		}
	}()
	time.Sleep(20 * time.Millisecond)
	c.End()
	c.End() // twice is fine
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("sends still blocked after End")
	}
	select {
	case <-c.Done():
	default:
		t.Fatal("Done not closed")
	}
}

func TestOutboxFlushAndClose(t *testing.T) {
	c := newCall()
	c.Send(Ev("a"))
	if c.Flush(20 * time.Millisecond) {
		t.Fatal("an item nobody wrote can't be flushed")
	}
	<-c.Outbox()
	c.ItemDone()
	if !c.Flush(time.Second) {
		t.Fatal("everything written: flushed")
	}
	c.CloseOutbox()
	c.Send(Ev("dropped"))
	if len(c.Outbox()) != 0 {
		t.Fatal("a send after CloseOutbox is dropped")
	}
}

type recSink struct {
	put     int
	turns   []int
	flushes int
}

func (r *recSink) Put(p []byte)     { r.put += len(p) }
func (r *recSink) EndTurn(turn int) { r.turns = append(r.turns, turn) }
func (r *recSink) Flush()           { r.flushes++ }

func TestAudioGoesOutOnTheActiveTransport(t *testing.T) {
	c := newCall()
	if c.Transport() != "ws" {
		t.Fatal("ws until an offer")
	}
	c.PutAudio([]byte{1, 2})
	c.EndAudioTurn(1) // ws: no marker
	c.FlushAudio()    // ws: nothing to flush
	if it := <-c.Outbox(); string(it.([]byte)) != "\x01\x02" {
		t.Fatalf("ws audio %v", it)
	}
	c.ItemDone()
	s := &recSink{}
	c.SetSink(s)
	c.PutAudio(make([]byte, 960))
	c.EndAudioTurn(3)
	c.FlushAudio()
	if c.Transport() != "rtc" || s.put != 960 || len(s.turns) != 1 || s.turns[0] != 3 || s.flushes != 1 {
		t.Fatalf("rtc sink %+v", s)
	}
}

func TestMsOrDashAndItoa(t *testing.T) {
	tests := []struct {
		in   int
		want string
	}{{-1, "-"}, {0, "0"}, {7, "7"}, {1234, "1234"}}
	for _, tt := range tests {
		if got := MsOrDash(tt.in); got != tt.want {
			t.Errorf("MsOrDash(%d) = %s", tt.in, got)
		}
	}
	if itoa(-12) != "-12" {
		t.Fatal("itoa negative")
	}
}

func FuzzCandidateTypes(f *testing.F) {
	f.Add("a=candidate:1 1 udp 2130706431 10.0.0.1 5000 typ host\r\n")
	f.Add("a=candidate:2 1 udp 1 1.2.3.4 5 typ\na=candidate:x typ srflx")
	f.Fuzz(func(t *testing.T, sdp string) {
		total := 0
		for typ, n := range CandidateTypes(sdp) {
			if typ == "" || n <= 0 {
				t.Fatalf("bad count %q=%d", typ, n)
			}
			total += n
		}
		if total > strings.Count(sdp, "a=candidate:") {
			t.Fatalf("%d candidates counted from %d lines", total, strings.Count(sdp, "a=candidate:"))
		}
	})
}

func FuzzPyRepr(f *testing.F) {
	f.Add("That's")
	f.Add(`a'b"c\`)
	f.Fuzz(func(t *testing.T, s string) {
		r := PyRepr(s)
		if len(r) < 2 || r[0] != r[len(r)-1] || (r[0] != '\'' && r[0] != '"') {
			t.Fatalf("PyRepr(%q) = %s", s, r)
		}
	})
}

func speech(n int) []byte {
	b := make([]byte, n)
	for i := 0; i < n/2; i++ {
		binary.LittleEndian.PutUint16(b[2*i:], uint16(int16(i*37%8000-4000)))
	}
	return b
}

// The per-20 ms work on a mic chunk: RMS, then the bridge's accounting.
func BenchmarkRMS16(b *testing.B) {
	chunk := speech(640)
	b.ReportAllocs()
	for b.Loop() {
		RMS16(chunk)
	}
}

func BenchmarkMicToLive(b *testing.B) {
	c := newCall()
	chunk := speech(640)
	now := time.Now()
	b.ReportAllocs()
	for b.Loop() {
		c.MicToLive(chunk, 0.05, 0.01, 180*MicBytesPerS, now)
		if len(c.answer) > 30*MicBytesPerS {
			c.ClearAnswer()
		}
	}
}

func BenchmarkMicReceived(b *testing.B) {
	c := newCall()
	b.ReportAllocs()
	for b.Loop() {
		c.MicReceived(640)
	}
}

func BenchmarkEncodeSayEvent(b *testing.B) {
	m := Ev("say", "text", "Okay. Next question: FAKE FLOW.", "kind", "question", "redelivered", false)
	b.ReportAllocs()
	for b.Loop() {
		if _, err := Encode(m); err != nil {
			b.Fatal(err)
		}
	}
}
