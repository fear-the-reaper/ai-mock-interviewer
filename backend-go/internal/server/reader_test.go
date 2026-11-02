package server

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/netconfig"
)

// readLog waits for the interview's log to contain want (the file is written as events happen).
func readLog(t *testing.T, dir, want string) string {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for {
		matches, _ := filepath.Glob(filepath.Join(dir, "interviews", "*_dev-*.log"))
		if len(matches) == 1 {
			b, err := os.ReadFile(matches[0])
			if err == nil && strings.Contains(string(b), want) {
				return string(b)
			}
		}
		if time.Now().After(deadline) {
			t.Fatalf("no interview log with %q (files %v)", want, matches)
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// The reader's handling of every client event before an offer (routes/_session.py _reader),
// checked through the interview log.
func TestReaderHandlesEveryClientEvent(t *testing.T) {
	_, url, dir := newTestServer(t, 0)
	ws := dial(t, url)
	send(t, ws, map[string]any{"event": "hello", "name": "Ann"})
	readLog(t, dir, "send text turn 'Begin.'")
	steps := []struct {
		name string
		send func()
		want string
	}{
		{"a ping is counted at DEBUG", func() { send(t, ws, map[string]any{"event": "ping"}) }, "← ping (1)"},
		{"bad JSON is ignored", func() {
			if err := ws.WriteMessage(websocket.TextMessage, []byte("{not json")); err != nil {
				t.Fatal(err)
			}
		}, "bad JSON frame ignored"},
		{"an unknown event is logged", func() { send(t, ws, map[string]any{"event": "dance"}) }, "unknown client event 'dance'"},
		{"auth is accepted silently", func() { send(t, ws, map[string]any{"event": "auth"}) }, "← auth"},
		{"ice before the offer is ignored", func() {
			send(t, ws, map[string]any{"event": "ice", "candidate": map[string]any{"candidate": "x"}})
		}, "ice before offer ignored"},
		{"WebSocket audio before an offer goes to Live", func() {
			for i := 0; i < 51; i++ {
				if err := ws.WriteMessage(websocket.BinaryMessage, make([]byte, 640)); err != nil {
					t.Fatal(err)
				}
			}
		}, "got the audio from FE: 50 frames, 32000 bytes (640 per frame)"},
		{"a client playback_done counts on the ws transport", func() {
			send(t, ws, map[string]any{"event": "playback_done"})
		}, "← playback_done"},
		{"done_answering is ignored unless listening", func() {
			send(t, ws, map[string]any{"event": "done_answering"})
		}, "done_answering"},
		{"a bad offer is rejected and the session goes on", func() {
			send(t, ws, map[string]any{"event": "offer", "sdp": "v=0\r\nnot an sdp"})
		}, "offer rejected"},
	}
	for _, st := range steps {
		t.Run(st.name, func(t *testing.T) {
			st.send()
			readLog(t, dir, st.want)
		})
	}
	send(t, ws, map[string]any{"event": "end"})
	if code, _ := closeCode(t, ws); code != CloseNormal {
		t.Fatalf("close %d", code)
	}
}

func TestStartupLines(t *testing.T) {
	stun := []netconfig.IceServer{{URLs: []string{netconfig.GoogleSTUN}}}
	tests := []struct {
		name string
		set  config.Settings
		ice  []netconfig.IceServer
		want []string
	}{
		{"local defaults", config.Settings{LiveMode: "fake", LogDir: "logs", InterviewLogs: true}, nil, []string{
			"env=development dev_room=off lm_fake=off max_concurrent_interviews=unlimited live=fake",
			"ice servers: (none: host candidates only)",
			"interview logs: logs/interviews/",
		}},
		{"production with a cap and logs off", config.Settings{Env: "Production", LiveMode: "vertex", DevRoom: true,
			MaxConcurrentInterviews: 1, LogDir: "/l"}, stun, []string{
			"env=production dev_room=on lm_fake=off max_concurrent_interviews=1 live=vertex",
			"ice servers: stun:stun.l.google.com:19302",
			"interview logs: /l/interviews/ (off: INTERVIEW_LOGS=0)",
		}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got := StartupLines(tt.set, tt.ice)
			if strings.Join(got, "\n") != strings.Join(tt.want, "\n") {
				t.Fatalf("got\n%s\nwant\n%s", strings.Join(got, "\n"), strings.Join(tt.want, "\n"))
			}
		})
	}
}

func TestSlotsCount(t *testing.T) {
	s := NewSlots(2)
	if !s.Acquire("a") || !s.Acquire("b") || s.Acquire("c") || s.InUse() != 2 {
		t.Fatal("cap 2")
	}
	s.Release("a")
	s.Release("b")
	s.Release("x") // never below zero
	if s.InUse() != 0 || !NewSlots(0).Acquire("u") {
		t.Fatal("release and unlimited")
	}
}
