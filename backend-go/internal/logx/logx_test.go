package logx

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestFormatMatchesPythonLogFormat(t *testing.T) {
	ts := time.Date(2026, 10, 22, 14, 3, 11, 482_000_000, time.Local)
	tests := []struct {
		name  string
		lvl   Level
		actor string
		msg   string
		want  string
	}{
		{"info, five-letter actor", Info, "brain", "q=2/5", "2026-10-22 14:03:11.482 INFO  [brain] q=2/5\n"},
		{"short actor is padded", Info, "lm", "ok", "2026-10-22 14:03:11.482 INFO  [lm   ] ok\n"},
		{"WARNING is not cut", Warn, "live", "echo", "2026-10-22 14:03:11.482 WARNING [live ] echo\n"},
		{"debug, unicode", Debug, "ws", "← ping (1)", "2026-10-22 14:03:11.482 DEBUG [ws   ] ← ping (1)\n"},
		{"error", Error, "rtc", "x", "2026-10-22 14:03:11.482 ERROR [rtc  ] x\n"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := string(Format(ts, tt.lvl, tt.actor, tt.msg)); got != tt.want {
				t.Fatalf("got %q want %q", got, tt.want)
			}
		})
	}
}

func TestStderrLevelAndInterviewFileAtDebug(t *testing.T) {
	var buf bytes.Buffer
	Setup(Info, &buf)
	defer Setup(Info, nil)
	dir := t.TempDir()
	il, err := OpenInterview(dir, "dev-abc")
	if err != nil {
		t.Fatal(err)
	}
	l := il.Logger("live")
	l.Debugf("only in the file %d", 1)
	l.Infof("both")
	New("ws").Debugf("nowhere")
	il.Close()
	il.Close() // twice is fine
	file, _ := os.ReadFile(il.Path)
	if !strings.Contains(string(file), "DEBUG [live ] only in the file 1") ||
		!strings.Contains(string(file), "INFO  [live ] both") ||
		!strings.Contains(string(file), "[log  ] interview=dev-abc log file") ||
		!strings.Contains(string(file), "log closed") {
		t.Fatalf("file:\n%s", file)
	}
	if strings.Contains(buf.String(), "only in the file") || !strings.Contains(buf.String(), "both") ||
		strings.Contains(buf.String(), "nowhere") {
		t.Fatalf("stderr:\n%s", buf.String())
	}
	if !strings.HasSuffix(il.Path, "_dev-abc.log") || filepath.Dir(il.Path) != filepath.Join(dir, "interviews") {
		t.Fatalf("path %s", il.Path)
	}
}

func TestStemIsReusedFromAClientLog(t *testing.T) {
	dir := t.TempDir()
	idir := filepath.Join(dir, "interviews")
	_ = os.MkdirAll(idir, 0o755)
	_ = os.WriteFile(filepath.Join(idir, "2026-01-02T03-04-05_dev-x.client.log"), []byte("x"), 0o644)
	il, err := OpenInterview(dir, "dev-x")
	if err != nil {
		t.Fatal(err)
	}
	defer il.Close()
	if filepath.Base(il.Path) != "2026-01-02T03-04-05_dev-x.log" {
		t.Fatalf("stem not reused: %s", il.Path)
	}
}

func TestFromContext(t *testing.T) {
	dir := t.TempDir()
	il, _ := OpenInterview(dir, "dev-c")
	FromContext(WithInterview(context.Background(), il), "fake").Debugf("routed")
	FromContext(context.Background(), "fake").Debugf("not routed")
	il.Close()
	b, _ := os.ReadFile(il.Path)
	if !strings.Contains(string(b), "[fake ] routed") || strings.Contains(string(b), "not routed") {
		t.Fatalf("file:\n%s", b)
	}
}

func TestParseLevel(t *testing.T) {
	tests := []struct {
		in   string
		want Level
	}{{"debug", Debug}, {" INFO ", Info}, {"WARNING", Warn}, {"warn", Warn}, {"Error", Error}, {"x", Info}, {"", Info}}
	for _, tt := range tests {
		t.Run(tt.in, func(t *testing.T) {
			if got := ParseLevel(tt.in); got != tt.want {
				t.Fatalf("ParseLevel(%q) = %v", tt.in, got)
			}
		})
	}
}

func BenchmarkInterviewLoggerInfof(b *testing.B) {
	Setup(Warn, nil) // stderr off for INFO: only the file is written, as in production
	defer Setup(Info, nil)
	il, err := OpenInterview(b.TempDir(), "dev-bench")
	if err != nil {
		b.Fatal(err)
	}
	defer il.Close()
	l := il.Logger("ws")
	b.ReportAllocs()
	for b.Loop() {
		l.Infof("interview=%s got the audio from FE: %d frames, %d bytes", "dev-bench", 50, 32000)
	}
}
