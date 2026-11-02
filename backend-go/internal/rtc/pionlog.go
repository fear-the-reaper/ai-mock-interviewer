package rtc

import (
	"fmt"

	"github.com/pion/logging"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// pionLogs routes pion's logs to the interview's `[pion]` logger. As for the Python backend's
// third-party loggers (AMI-59), INFO and up are kept; DEBUG and TRACE only with LOG_LEVEL=DEBUG,
// so per-packet records are never built otherwise.
type pionLogs struct{ log *logx.Logger }

func (f pionLogs) NewLogger(scope string) logging.LeveledLogger {
	return pionLogger{log: f.log, scope: scope}
}

type pionLogger struct {
	log   *logx.Logger
	scope string
}

func (l pionLogger) debugOn() bool { return logx.StderrLevel() <= logx.Debug }

func (l pionLogger) emit(lvl logx.Level, msg string) {
	l.log.Log(lvl, "%s: %s", l.scope, msg)
}

func (l pionLogger) Trace(msg string) {
	if l.debugOn() {
		l.emit(logx.Debug, msg)
	}
}

func (l pionLogger) Tracef(format string, args ...any) {
	if l.debugOn() {
		l.emit(logx.Debug, fmt.Sprintf(format, args...))
	}
}

func (l pionLogger) Debug(msg string) {
	if l.debugOn() {
		l.emit(logx.Debug, msg)
	}
}

func (l pionLogger) Debugf(format string, args ...any) {
	if l.debugOn() {
		l.emit(logx.Debug, fmt.Sprintf(format, args...))
	}
}

func (l pionLogger) Info(msg string) { l.emit(logx.Info, msg) }
func (l pionLogger) Infof(format string, args ...any) {
	l.emit(logx.Info, fmt.Sprintf(format, args...))
}
func (l pionLogger) Warn(msg string) { l.emit(logx.Warn, msg) }
func (l pionLogger) Warnf(format string, args ...any) {
	l.emit(logx.Warn, fmt.Sprintf(format, args...))
}
func (l pionLogger) Error(msg string) { l.emit(logx.Error, msg) }
func (l pionLogger) Errorf(format string, args ...any) {
	l.emit(logx.Error, fmt.Sprintf(format, args...))
}
