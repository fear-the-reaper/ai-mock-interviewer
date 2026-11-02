package app

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

func init() { logx.Setup(logx.Warn, nil) }

func base() config.Settings {
	return config.Settings{
		Env: "development", LiveMode: "fake", VADSilenceMS: 2000, DevBank: "samples/general-bank-v2.json",
		InactivityWarnS: 60, InactivityCancelS: 120, LiveModel: "gemini-test", VoicePrompt: "v3",
	}
}

func TestBuild(t *testing.T) {
	tests := []struct {
		name    string
		change  func(*config.Settings)
		wantErr string // "" = builds
	}{
		{"the fake dev room builds", func(s *config.Settings) { s.DevRoom = true }, ""},
		{"production refuses the dev room and the fakes", func(s *config.Settings) {
			s.Env, s.DevRoom, s.LMFake = "production", true, true
		}, "ENV=production refuses [DEV_ROOM=1 LM_FAKE=1 LIVE_MODE=fake]"},
		// Rule 8: no real Live without the owner's flag, whatever else is set.
		{"vertex needs ALLOW_REAL_MODEL_CALLS", func(s *config.Settings) {
			s.LiveMode, s.GoogleCloudProject = "vertex", "fake-proj"
		}, "LIVE_MODE=vertex refused"},
		{"an unknown live mode", func(s *config.Settings) { s.LiveMode = "other" }, `LIVE_MODE="other"`},
		{"a bad ICE_SERVERS", func(s *config.Settings) { s.IceServers = "[{" }, "ICE_SERVERS is not valid JSON"},
		{"a missing bank file", func(s *config.Settings) { s.DevBank = "/nonexistent/bank.json" }, "no such file"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			s := base()
			tt.change(&s)
			srv, err := Build(s, Options{})
			switch {
			case tt.wantErr == "" && (err != nil || srv == nil):
				t.Fatalf("Build: %v", err)
			case tt.wantErr != "" && (err == nil || !strings.Contains(err.Error(), tt.wantErr)):
				t.Fatalf("Build error %v, want %q", err, tt.wantErr)
			}
		})
	}
}

func TestDevBankIsEmbeddedUnlessAFileIsGiven(t *testing.T) {
	s := base()
	b, where, err := devBank(s)
	if err != nil || len(b.Questions) != 4 || !strings.HasPrefix(where, "embedded") {
		t.Fatalf("embedded bank: %v %q %v", b, where, err)
	}
	path := filepath.Join(t.TempDir(), "bank.json")
	if err := os.WriteFile(path, []byte(`{"title":"t","closing":"Bye.","questions":[{"id":"q1","text":"Why?"}]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	s.DevBank = path
	b, where, err = devBank(s)
	if err != nil || len(b.Questions) != 1 || where != path {
		t.Fatalf("file bank: %v %q %v", b, where, err)
	}
}
