package logx

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
)

// Interview is one interview's DEBUG log file plus its summary and report JSON, under
// <LOG_DIR>/interviews/<YYYY-MM-DD>T<HH-MM-SS>_<interview_id>.{log,summary.json,report.json}
// (backend/app/interview_log.py). The browser's own log of the session is <stem>.client.log;
// whichever file comes first fixes the stem and the other reuses it.
type Interview struct {
	ID            string
	Dir           string
	Path          string
	SummaryPath   string
	ReportPath    string
	ClientLogPath string

	file *sink
	f    *os.File
	once sync.Once
	log  *Logger
}

// findStem is the stem already used for this interview's files (server or client log), the
// newest if there are several; "" before either exists.
func findStem(dir, id string) string {
	matches, _ := filepath.Glob(filepath.Join(dir, "*_"+id+".*log"))
	stems := map[string]struct{}{}
	for _, m := range matches {
		base := filepath.Base(m)
		stems[strings.SplitN(base, ".", 2)[0]] = struct{}{}
	}
	if len(stems) == 0 {
		return ""
	}
	list := make([]string, 0, len(stems))
	for s := range stems {
		list = append(list, s)
	}
	sort.Sort(sort.Reverse(sort.StringSlice(list)))
	return list[0]
}

// OpenInterview creates the interview's file under logDir/interviews and logs
// `[log] interview=<id> log file <path>` into it (as the Python backend does).
func OpenInterview(logDir, id string) (*Interview, error) {
	dir := filepath.Join(logDir, "interviews")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	stem := findStem(dir, id)
	if stem == "" {
		stem = time.Now().Format("2006-01-02T15-04-05") + "_" + id
	}
	base := filepath.Join(dir, stem)
	f, err := os.OpenFile(base+".log", os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		return nil, err
	}
	il := &Interview{
		ID:            id,
		Dir:           dir,
		Path:          base + ".log",
		SummaryPath:   base + ".summary.json",
		ReportPath:    base + ".report.json",
		ClientLogPath: base + ".client.log",
		file:          &sink{w: f, min: Debug},
		f:             f,
	}
	il.log = il.Logger("log")
	il.log.Infof("interview=%s log file %s", id, il.Path)
	return il, nil
}

// Logger returns an actor logger bound to this interview: stderr at LOG_LEVEL, the file at
// DEBUG. A nil Interview (INTERVIEW_LOGS=0) gives a process logger.
func (il *Interview) Logger(actor string) *Logger {
	if il == nil {
		return New(actor)
	}
	return &Logger{actor: actor, file: il.file}
}

// WriteSummary writes <stem>.summary.json (indent 2, as json.dumps(indent=2)).
func (il *Interview) WriteSummary(v any) error { return writeJSON(il.SummaryPath, v) }

// WriteReport writes <stem>.report.json.
func (il *Interview) WriteReport(v any) error { return writeJSON(il.ReportPath, v) }

func writeJSON(path string, v any) error {
	var b strings.Builder
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(v); err != nil {
		return err
	}
	return os.WriteFile(path, []byte(strings.TrimRight(b.String(), "\n")), 0o644)
}

// Close logs `log closed` and closes the file. Safe to call twice.
func (il *Interview) Close() {
	if il == nil {
		return
	}
	il.once.Do(func() {
		il.log.Infof("interview=%s log closed %s (summary %s)", il.ID, filepath.Base(il.Path),
			filepath.Base(il.SummaryPath))
		il.file.mu.Lock()
		if err := il.f.Close(); err != nil {
			New("log").Warnf("interview=%s log file close: %v", il.ID, err)
		}
		il.file.w = discard{}
		il.file.mu.Unlock()
	})
}

type discard struct{}

func (discard) Write(p []byte) (int, error) { return len(p), nil }

type ctxKey struct{}

// WithInterview tags a context with the interview, so code reached through it (the Live
// connector, the fake Live) logs into the interview's file.
func WithInterview(ctx context.Context, il *Interview) context.Context {
	return context.WithValue(ctx, ctxKey{}, il)
}

// FromContext is an actor logger for the context's interview (a process logger without one).
func FromContext(ctx context.Context, actor string) *Logger {
	il, _ := ctx.Value(ctxKey{}).(*Interview)
	return il.Logger(actor)
}
