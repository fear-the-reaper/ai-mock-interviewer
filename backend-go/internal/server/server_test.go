package server

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"math"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gorilla/websocket"
	"github.com/hraban/opus"
	"github.com/pion/webrtc/v4"
	"github.com/pion/webrtc/v4/pkg/media"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/interview"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live/fakelive"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/samples"
)

func init() { logx.Setup(logx.Warn, nil) }

func newTestServer(t *testing.T, limit int) (*httptest.Server, string, string) {
	t.Helper()
	set := config.Load()
	logDir := t.TempDir()
	set.DevRoom, set.InterviewLogs, set.LogDir, set.MaxConcurrentInterviews = true, true, logDir, limit
	set.VADSilenceMS, set.MicEnergyThreshold, set.AnswerBufferMaxS, set.VoicePrompt = 150, 0.01, 180, "v3"
	set.InactivityWarnS, set.InactivityCancelS = 60, 120
	cfg := fakelive.DefaultConfig()
	cfg.Speed, cfg.TextToToolS, cfg.EOSToToolS, cfg.ResponseToAudioS, cfg.ConnectS = 4, 0.05, 0.05, 0.05, 0.01
	cfg.MinLineS, cfg.LineWPS, cfg.VADSilenceMS = 0.3, 30, 150
	voice, err := fakelive.NewVoice("", cfg.ChunkMS)
	if err != nil {
		t.Fatal(err)
	}
	bank, _ := interview.ParseBank(samples.GeneralBankV2, "test")
	srv := New(set, nil, fakelive.NewConnector(cfg, voice, "gemini-test"), bank, "test bank")
	ts := httptest.NewServer(srv.Handler())
	t.Cleanup(ts.Close)
	return ts, "ws" + strings.TrimPrefix(ts.URL, "http") + "/ws/dev", logDir
}

func dial(t *testing.T, url string) *websocket.Conn {
	t.Helper()
	c, resp, err := websocket.DefaultDialer.Dial(url, nil)
	if err != nil {
		t.Fatal(err)
	}
	if resp != nil && resp.Body != nil {
		_ = resp.Body.Close() // the upgrade response has no body to read
	}
	t.Cleanup(func() { _ = c.Close() })
	return c
}

func send(t *testing.T, c *websocket.Conn, v map[string]any) {
	t.Helper()
	if err := c.WriteJSON(v); err != nil {
		t.Fatal(err)
	}
}

// closeCode reads until the server closes and returns its close code.
func closeCode(t *testing.T, c *websocket.Conn) (int, string) {
	t.Helper()
	_ = c.SetReadDeadline(time.Now().Add(5 * time.Second))
	for {
		_, _, err := c.ReadMessage()
		if err != nil {
			var ce *websocket.CloseError
			if errors.As(err, &ce) {
				return ce.Code, ce.Text
			}
			t.Fatalf("no close frame: %v", err)
		}
	}
}

// Ported from backend/tests/test_dev_name.py.
func TestOfferBeforeANameCloses4422(t *testing.T) {
	_, url, _ := newTestServer(t, 0)
	c := dial(t, url)
	send(t, c, map[string]any{"event": "hello", "name": "   "})
	send(t, c, map[string]any{"event": "offer", "sdp": "v=0"})
	if code, reason := closeCode(t, c); code != CloseName || reason != "name required" {
		t.Fatalf("close %d %q", code, reason)
	}
}

func TestNoHelloInTimeCloses4422(t *testing.T) {
	old := NameTimeout
	NameTimeout = 200 * time.Millisecond
	defer func() { NameTimeout = old }()
	_, url, _ := newTestServer(t, 0)
	c := dial(t, url)
	if code, _ := closeCode(t, c); code != CloseName {
		t.Fatalf("close %d", code)
	}
}

func TestEndBeforeANameClosesNormally(t *testing.T) {
	_, url, _ := newTestServer(t, 0)
	c := dial(t, url)
	send(t, c, map[string]any{"event": "end"})
	if code, _ := closeCode(t, c); code != CloseNormal {
		t.Fatalf("close %d", code)
	}
}

// Ported from test_slots.py: the dev room shares the cap; a refusal is 4429 and leaks no slot.
func TestBusyIs4429AndTheSlotIsReleased(t *testing.T) {
	_, url, _ := newTestServer(t, 1)
	a := dial(t, url)
	send(t, a, map[string]any{"event": "hello", "name": "Ann"})
	time.Sleep(200 * time.Millisecond)
	b := dial(t, url)
	send(t, b, map[string]any{"event": "hello", "name": "Bob"})
	if code, reason := closeCode(t, b); code != CloseBusy || reason != BusyReason {
		t.Fatalf("close %d %q", code, reason)
	}
	send(t, a, map[string]any{"event": "end"})
	if code, _ := closeCode(t, a); code != CloseNormal {
		t.Fatalf("the first interview ends with 1000, got %d", code)
	}
	time.Sleep(100 * time.Millisecond)
	c := dial(t, url)
	send(t, c, map[string]any{"event": "hello", "name": "Cy"})
	_ = c.SetReadDeadline(time.Now().Add(3 * time.Second))
	var first map[string]any
	if err := c.ReadJSON(&first); err != nil || first["event"] != "log_file" {
		t.Fatalf("a freed slot starts the next interview: %v %v", first, err)
	}
}

func TestHealthAndDevPage(t *testing.T) {
	ts, _, _ := newTestServer(t, 0)
	for path, want := range map[string]string{"/health": `{"status":"ok"}`, "/dev": "<"} {
		req, rerr := http.NewRequestWithContext(context.Background(), http.MethodGet, ts.URL+path, nil)
		if rerr != nil {
			t.Fatal(rerr)
		}
		resp, err := ts.Client().Do(req)
		if err != nil || resp.StatusCode != 200 {
			t.Fatalf("%s: %v %v", path, resp, err)
		}
		var b strings.Builder
		buf := make([]byte, 64)
		n, _ := resp.Body.Read(buf)
		b.Write(buf[:n])
		if err := resp.Body.Close(); err != nil {
			t.Fatal(err)
		}
		if !strings.HasPrefix(strings.TrimSpace(b.String()), want) {
			t.Fatalf("%s: %q", path, b.String())
		}
	}
}

// The whole dev room over the real protocol: a pion "browser" sends `hello`, its offer, gets the
// answer, answers each question with a tone when the state turns to listening, and the
// interview ends COMPLETE with `timings`, `ended` and close 1000.
func TestDevRoomEndToEnd(t *testing.T) {
	_, url, _ := newTestServer(t, 0)
	ws := dial(t, url)
	pc, err := webrtc.NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = pc.Close() }() // test teardown
	mic, _ := webrtc.NewTrackLocalStaticSample(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus,
		ClockRate: 48000, Channels: 2}, "audio", "mic")
	_, _ = pc.AddTrack(mic)
	var mu sync.Mutex
	inbound := 0
	pc.OnTrack(func(tr *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		for {
			if _, _, err := tr.ReadRTP(); err != nil {
				return
			}
			mu.Lock()
			inbound++
			mu.Unlock()
		}
	})
	offer, _ := pc.CreateOffer(nil)
	gathered := webrtc.GatheringCompletePromise(pc)
	_ = pc.SetLocalDescription(offer)
	<-gathered
	send(t, ws, map[string]any{"event": "hello", "name": "Load Tester 1"})
	send(t, ws, map[string]any{"event": "offer", "sdp": pc.LocalDescription().SDP})

	enc, _ := opus.NewEncoder(48000, 1, opus.AppVoIP)
	speak := make(chan bool, 8)
	stop := make(chan struct{})
	defer close(stop)
	go func() { // the mic: 20 ms frames in real time, a tone while answering
		pcm := make([]int16, 960)
		pkt := make([]byte, 1500)
		left, n := 0, 0
		tick := time.NewTicker(20 * time.Millisecond)
		defer tick.Stop()
		for {
			select {
			case <-stop:
				return
			case <-speak:
				left = 20 // 400 ms of speech
			case <-tick.C:
			}
			for i := range pcm {
				pcm[i] = 0
				if left > 0 {
					pcm[i] = int16(8000 * math.Sin(2*math.Pi*300*float64(n*960+i)/48000))
				}
			}
			if left > 0 {
				left--
			}
			n++
			m, _ := enc.Encode(pcm, pkt)
			_ = mic.WriteSample(media.Sample{Data: append([]byte(nil), pkt[:m]...), Duration: 20 * time.Millisecond})
		}
	}()

	var kinds, order []string
	status := ""
	_ = ws.SetReadDeadline(time.Now().Add(60 * time.Second))
	spoken := false
	for status == "" {
		_, data, err := ws.ReadMessage()
		if err != nil {
			t.Fatalf("socket: %v (events %v)", err, order)
		}
		var ev map[string]any
		if json.Unmarshal(data, &ev) != nil {
			t.Fatalf("not JSON: %s", data)
		}
		e := ev["event"].(string)
		if e != "progress" && e != "state" {
			order = append(order, e)
		}
		switch e {
		case "answer":
			if err := pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeAnswer,
				SDP: ev["sdp"].(string)}); err != nil {
				t.Fatal(err)
			}
		case "say":
			kinds = append(kinds, ev["kind"].(string))
		case "state":
			if ev["state"] == "saying" {
				spoken = true
			}
			if ev["state"] == "listening" && spoken {
				spoken = false
				go func() { time.Sleep(100 * time.Millisecond); speak <- true }()
			}
		case "ended":
			status = ev["status"].(string)
		}
	}
	if status != "COMPLETE" {
		t.Fatalf("status %s", status)
	}
	if strings.Join(kinds, ",") != "greeting,question,question,question,question,closing,feedback" {
		t.Fatalf("say kinds %v", kinds)
	}
	if order[0] != "log_file" || order[len(order)-2] != "timings" {
		t.Fatalf("event order %v", order)
	}
	if code, _ := closeCode(t, ws); code != CloseNormal {
		t.Fatalf("close %d", code)
	}
	mu.Lock()
	defer mu.Unlock()
	if inbound < 100 {
		t.Fatalf("the browser received %d interviewer RTP packets", inbound)
	}
}

func TestRMSOfTheTestTone(t *testing.T) {
	// keep the test tone above the fake's VAD threshold (0.01) after Opus and 16 kHz decoding
	b := make([]byte, 640)
	for i := 0; i < 320; i++ {
		binary.LittleEndian.PutUint16(b[2*i:], uint16(int16(8000*math.Sin(float64(i)))))
	}
	if r := rmsOf(b); r < 0.1 {
		t.Fatalf("rms %v", r)
	}
}

func rmsOf(b []byte) float64 {
	var s float64
	for i := 0; i+1 < len(b); i += 2 {
		v := float64(int16(binary.LittleEndian.Uint16(b[i:])))
		s += v * v
	}
	return math.Sqrt(s/float64(len(b)/2)) / 32768
}
