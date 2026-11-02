// Command loadserver is tests/load/server.py for the Go backend: the dev room on 127.0.0.1:8001
// with the fake Live, the probe on 127.0.0.1:8002, so QA's tests/load/client.py drives it
// unchanged.
//
// It forces ENV=development DEV_ROOM=1 LM_FAKE=1 INTERVIEW_LOGS=1 LIVE_MODE=fake and Google
// STUN as ICE_SERVERS (server.py's FORCED), blanks every Supabase and GCP setting, runs from
// OUT (refusing an OUT with a .env), and refuses to start with ALLOW_REAL_MODEL_CALLS set: no
// Gemini call can come out of it (CLAUDE.md rule 8).
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"net"
	"net/http"
	"net/http/pprof"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/app"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live/fakelive"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/netconfig"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/probe"
)

var blanked = []string{
	"GOOGLE_CLOUD_PROJECT", "SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_KEY",
	"SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL",
}

func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, "loadserver: "+format+"\n", args...)
	os.Exit(1)
}

func main() {
	port := flag.Int("port", 8001, "app port (127.0.0.1)")
	probePort := flag.Int("probe-port", 8002, "probe port (127.0.0.1)")
	out := flag.String("out", envOr("LOAD_OUT", "out"), "output directory (logs, probe.jsonl); must hold no .env")
	voice := flag.String("voice", os.Getenv("LOAD_VOICE"), "16 or 24 kHz mono 16-bit WAV for the interviewer "+
		"(default: synthetic speech-shaped noise)")
	flag.Parse()

	if v := strings.ToLower(strings.TrimSpace(os.Getenv("ALLOW_REAL_MODEL_CALLS"))); v != "" && v != "0" && v != "false" {
		fail("refusing to start with ALLOW_REAL_MODEL_CALLS set (no Gemini calls)")
	}
	dir, err := filepath.Abs(*out)
	if err != nil {
		fail("%v", err)
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		fail("%v", err)
	}
	voicePath := *voice
	if voicePath != "" {
		if voicePath, err = filepath.Abs(voicePath); err != nil {
			fail("%v", err)
		}
	}
	if err := os.Chdir(dir); err != nil {
		fail("%v", err)
	}
	if _, err := os.Stat(".env"); err == nil {
		fail("%s/.env exists; use an output directory without one", dir)
	}
	setenv := func(k, v string) {
		if err := os.Setenv(k, v); err != nil {
			fail("setenv %s: %v", k, err)
		}
	}
	if err := os.Unsetenv("GOOGLE_APPLICATION_CREDENTIALS"); err != nil {
		fail("unsetenv: %v", err)
	}
	for _, k := range blanked {
		setenv(k, "")
	}
	forced := map[string]string{
		"ENV": "development", "DEV_ROOM": "1", "LM_FAKE": "1", "INTERVIEW_LOGS": "1",
		"ICE_SERVERS": `[{"urls":"` + netconfig.GoogleSTUN + `"}]`, "LIVE_MODE": "fake",
		"LOG_DIR": filepath.Join(dir, "logs"),
	}
	for k, v := range forced {
		setenv(k, v)
	}
	if os.Getenv("LOG_LEVEL") == "" {
		setenv("LOG_LEVEL", "INFO")
	}

	set := config.Load()
	logx.Setup(logx.ParseLevel(set.LogLevel), nil)
	srv, err := app.Build(set, app.Options{Voice: voicePath})
	if err != nil {
		fail("%v", err)
	}
	fmt.Fprintf(os.Stderr, "loadserver: fake Live %s\n", fakelive.ConfigFromEnv(set.VADSilenceMS))

	p := probe.New(filepath.Join(dir, "probe.jsonl"), fakelive.OpenSessions, runtime.NumGoroutine)
	go p.Run(context.Background()) // for the life of the process
	go func() {
		// The probe port (127.0.0.1 only) also serves Go's profiler, for RESULTS.md's profile:
		//   go tool pprof -top http://127.0.0.1:8002/debug/pprof/profile?seconds=60
		mux := http.NewServeMux()
		mux.Handle("/probe", p.Handler())
		mux.HandleFunc("/debug/pprof/", pprof.Index)
		mux.HandleFunc("/debug/pprof/profile", pprof.Profile)
		addr := net.JoinHostPort("127.0.0.1", strconv.Itoa(*probePort))
		if err := http.ListenAndServe(addr, mux); err != nil {
			fail("probe: %v", err)
		}
	}()
	addr := net.JoinHostPort("127.0.0.1", strconv.Itoa(*port))
	logx.New("app").Infof("listening on http://%s (probe on 127.0.0.1:%d)", addr, *probePort)
	if err := http.ListenAndServe(addr, srv.Handler()); err != nil && !errors.Is(err, http.ErrServerClosed) {
		fail("%v", err)
	}
}

func envOr(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}
