// Package logx is the per-actor logger: every line is `time LEVEL [actor] message`, the same
// format as backend/app/log.py, so the per-interview files read the same in both backends.
//
// A process logger writes to stderr at LOG_LEVEL. An interview logger (Interview.Logger) writes
// to stderr at LOG_LEVEL and to the interview's own file at DEBUG, which is what the Python
// backend does with its contextvar-routed file handler.
package logx

import (
	"fmt"
	"io"
	"os"
	"strings"
	"sync"
	"time"
)

// Level of a record; the numbers order them.
type Level int

// The levels, as Python's logging numbers them.
const (
	Debug Level = 10
	Info  Level = 20
	Warn  Level = 30
	Error Level = 40
)

func (l Level) String() string {
	switch l {
	case Debug:
		return "DEBUG"
	case Info:
		return "INFO"
	case Warn:
		return "WARNING"
	default:
		return "ERROR"
	}
}

// ParseLevel reads LOG_LEVEL (DEBUG, INFO, WARNING/WARN, ERROR); anything else is INFO.
func ParseLevel(s string) Level {
	switch strings.ToUpper(strings.TrimSpace(s)) {
	case "DEBUG":
		return Debug
	case "WARNING", "WARN":
		return Warn
	case "ERROR":
		return Error
	default:
		return Info
	}
}

// sink is one output with its own minimum level.
type sink struct {
	mu  sync.Mutex
	w   io.Writer
	min Level
}

func (s *sink) write(lvl Level, line []byte) {
	if s == nil || lvl < s.min {
		return
	}
	s.mu.Lock()
	_, _ = s.w.Write(line) // a logger has nowhere to report its own write failure
	s.mu.Unlock()
}

var (
	stderrMu sync.RWMutex
	stderr   = &sink{w: os.Stderr, min: Info}
)

// Setup sets the stderr level (LOG_LEVEL) and, for tests, the writer.
func Setup(level Level, w io.Writer) {
	stderrMu.Lock()
	defer stderrMu.Unlock()
	if w == nil {
		w = os.Stderr
	}
	stderr = &sink{w: w, min: level}
}

func currentStderr() *sink {
	stderrMu.RLock()
	defer stderrMu.RUnlock()
	return stderr
}

// StderrLevel is the level the terminal shows.
func StderrLevel() Level { return currentStderr().min }

// Logger logs for one actor, to stderr and optionally to an interview file.
type Logger struct {
	actor string
	file  *sink
}

// New returns a process logger for an actor (`ws`, `rtc`, `live`, ...).
func New(actor string) *Logger { return &Logger{actor: actor} }

// Actor is the logger's actor name.
func (l *Logger) Actor() string { return l.actor }

// Enabled reports whether a record at this level reaches any output (skip costly formatting).
func (l *Logger) Enabled(lvl Level) bool {
	if l.file != nil && lvl >= l.file.min {
		return true
	}
	return lvl >= currentStderr().min
}

// Format renders one line exactly as backend/app/log.py does:
// "%(asctime)s.%(msecs)03d %(levelname)-5s [%(actor)-5s] %(message)s".
func Format(t time.Time, lvl Level, actor, msg string) []byte {
	var b strings.Builder
	b.Grow(40 + len(msg))
	b.WriteString(t.Format("2006-01-02 15:04:05.000"))
	b.WriteByte(' ')
	name := lvl.String()
	b.WriteString(name)
	for i := len(name); i < 5; i++ {
		b.WriteByte(' ')
	}
	b.WriteString(" [")
	b.WriteString(actor)
	for i := len(actor); i < 5; i++ {
		b.WriteByte(' ')
	}
	b.WriteString("] ")
	b.WriteString(msg)
	b.WriteByte('\n')
	return []byte(b.String())
}

// Log writes one record.
func (l *Logger) Log(lvl Level, format string, args ...any) {
	if !l.Enabled(lvl) {
		return
	}
	msg := format
	if len(args) > 0 {
		msg = fmt.Sprintf(format, args...)
	}
	line := Format(time.Now(), lvl, l.actor, msg)
	currentStderr().write(lvl, line)
	l.file.write(lvl, line)
}

// Debugf logs at DEBUG (kept in the interview file; stderr only with LOG_LEVEL=DEBUG).
func (l *Logger) Debugf(format string, args ...any) { l.Log(Debug, format, args...) }

// Infof logs at INFO.
func (l *Logger) Infof(format string, args ...any) { l.Log(Info, format, args...) }

// Warnf logs at WARNING.
func (l *Logger) Warnf(format string, args ...any) { l.Log(Warn, format, args...) }

// Errorf logs at ERROR.
func (l *Logger) Errorf(format string, args ...any) { l.Log(Error, format, args...) }
