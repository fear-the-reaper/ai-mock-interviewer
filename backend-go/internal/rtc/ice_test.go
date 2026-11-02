package rtc

import (
	"bytes"
	"strings"
	"testing"

	"github.com/pion/webrtc/v4"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// answeredPeer is a server peer that has answered a pion "browser"'s offer.
func answeredPeer(t *testing.T) (*Peer, *call.Call) {
	t.Helper()
	c := newCall()
	p, err := NewPeer(c, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(p.Close)
	browser, err := webrtc.NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = browser.Close() }) // test teardown
	if _, err := browser.AddTransceiverFromKind(webrtc.RTPCodecTypeAudio); err != nil {
		t.Fatal(err)
	}
	offer, err := browser.CreateOffer(nil)
	if err != nil {
		t.Fatal(err)
	}
	if err := browser.SetLocalDescription(offer); err != nil {
		t.Fatal(err)
	}
	if _, err := p.Answer(offer.SDP); err != nil {
		t.Fatal(err)
	}
	return p, c
}

func TestAddICE(t *testing.T) {
	p, c := answeredPeer(t)
	tests := []struct {
		name    string
		cand    map[string]any
		wantErr bool
	}{
		{"end of candidates", map[string]any{"candidate": ""}, false},
		{"no candidate key", map[string]any{}, false},
		{"a host candidate", map[string]any{
			"candidate": "candidate:1 1 udp 2130706431 127.0.0.1 50000 typ host", "sdpMid": "0", "sdpMLineIndex": 0.0,
		}, false},
		{"a malformed candidate", map[string]any{"candidate": "candidate:not a candidate", "sdpMid": "0"}, true},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if err := p.AddICE(tt.cand); (err != nil) != tt.wantErr {
				t.Fatalf("AddICE error %v, want error %v", err, tt.wantErr)
			}
		})
	}
	if got := c.Conn.Summary("", false).Get("rtc").(call.Msg).Get("remote_candidates").(call.Msg).Get("host"); got == nil {
		t.Fatal("the trickled host candidate is counted")
	}
}

func TestPionLogsKeepInfoAndUpAndDebugOnlyWithDebug(t *testing.T) {
	tests := []struct {
		name   string
		level  logx.Level
		emit   func(l pionLogger)
		logged bool
	}{
		{"info", logx.Info, func(l pionLogger) { l.Info("ice up") }, true},
		{"infof", logx.Info, func(l pionLogger) { l.Infof("ice %s", "up") }, true},
		{"warn", logx.Info, func(l pionLogger) { l.Warn("w") }, true},
		{"warnf", logx.Info, func(l pionLogger) { l.Warnf("w %d", 1) }, true},
		{"error", logx.Info, func(l pionLogger) { l.Error("e") }, true},
		{"errorf", logx.Info, func(l pionLogger) { l.Errorf("e %d", 1) }, true},
		{"debug at INFO", logx.Info, func(l pionLogger) { l.Debug("d") }, false},
		{"debugf at INFO", logx.Info, func(l pionLogger) { l.Debugf("d %d", 1) }, false},
		{"trace at INFO", logx.Info, func(l pionLogger) { l.Trace("t") }, false},
		{"tracef at INFO", logx.Info, func(l pionLogger) { l.Tracef("t %d", 1) }, false},
		{"debug at DEBUG", logx.Debug, func(l pionLogger) { l.Debug("d") }, true},
		{"debugf at DEBUG", logx.Debug, func(l pionLogger) { l.Debugf("d %d", 1) }, true},
		{"trace at DEBUG", logx.Debug, func(l pionLogger) { l.Trace("t") }, true},
		{"tracef at DEBUG", logx.Debug, func(l pionLogger) { l.Tracef("t %d", 1) }, true},
	}
	defer logx.Setup(logx.Warn, nil)
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			var buf bytes.Buffer
			logx.Setup(tt.level, &buf)
			tt.emit(pionLogs{log: logx.New("pion")}.NewLogger("ice").(pionLogger))
			if got := strings.Contains(buf.String(), "[pion ] ice: "); got != tt.logged {
				t.Fatalf("logged=%v, want %v: %q", got, tt.logged, buf.String())
			}
		})
	}
}
