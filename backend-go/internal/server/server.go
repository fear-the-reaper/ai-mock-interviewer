// Package server is the HTTP side: /health, and with DEV_ROOM=1 the dev room (/dev and
// /ws/dev), speaking the Python backend's client protocol (routes/dev.py, routes/_session.py).
package server

import (
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/interview"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/netconfig"
)

//go:embed static/dev.html
var devPage []byte

// NameTimeout is how long the dev room waits for `hello` with a name (a var for tests).
var NameTimeout = 30 * time.Second

// Server holds what every interview shares.
type Server struct {
	set      config.Settings
	ice      []netconfig.IceServer
	connect  live.Connector
	bank     *interview.Bank
	bankPath string
	slots    *Slots
	log      *logx.Logger
	upgrader websocket.Upgrader
}

// New builds the server; bankPath is only for the log line.
func New(set config.Settings, ice []netconfig.IceServer, connect live.Connector, bank *interview.Bank,
	bankPath string,
) *Server {
	return &Server{
		set: set, ice: ice, connect: connect, bank: bank, bankPath: bankPath,
		slots: NewSlots(set.MaxConcurrentInterviews), log: logx.New("ws"),
		upgrader: websocket.Upgrader{
			ReadBufferSize: 4096, WriteBufferSize: 4096,
			// WebSockets carry no CORS; the dev room has no auth by design (DEV_ROOM=1 only).
			CheckOrigin: func(*http.Request) bool { return true },
		},
	}
}

// Handler is the HTTP mux.
func (srv *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"status":"ok"}`)) // a failed write: the client left
	})
	if srv.set.DevRoom {
		mux.HandleFunc("GET /dev", func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			_, _ = w.Write(devPage) // a failed write: the client left
		})
		mux.HandleFunc("/ws/dev", srv.devSocket)
		srv.log.Infof("DEV_ROOM=1: /dev page and /ws/dev socket enabled (no auth)")
	}
	return mux
}

func newDevID() string {
	var b [4]byte
	_, _ = rand.Read(b[:]) // crypto/rand.Read never fails (Go 1.24+: it crashes instead)
	return "dev-" + hex.EncodeToString(b[:])
}

// awaitName reads frames until `hello` carries a valid name; "" after closing the socket (4422
// for an `offer` before the name or a timeout; 1000 for `end`).
func (srv *Server) awaitName(sock *socket) string {
	deadline := time.Now().Add(NameTimeout)
	reason := "name required"
	// Deadline errors mean a broken conn; the read below reports it.
	_ = sock.conn.SetReadDeadline(deadline)
	defer func() { _ = sock.conn.SetReadDeadline(time.Time{}) }()
	for {
		mt, data, err := sock.conn.ReadMessage()
		if err != nil {
			var ne interface{ Timeout() bool }
			if errors.As(err, &ne) && ne.Timeout() {
				reason = "name required (no hello with a name)"
				break
			}
			sock.markClosedByPeer()
			return ""
		}
		if mt != websocket.TextMessage {
			continue // mic audio before the interview starts: nothing to do with it
		}
		var ev map[string]any
		if json.Unmarshal(data, &ev) != nil {
			continue
		}
		switch kind, _ := ev["event"].(string); kind {
		case "hello":
			if name := interview.ValidName(ev["name"]); name != "" {
				return name
			}
			srv.log.Warnf("dev room: hello without a valid name (1-60 characters) ignored")
		case "offer":
			srv.log.Warnf("dev room closing code=%d: %s", CloseName, reason)
			sock.closeWith(CloseName, "name required")
			return ""
		case "end":
			sock.closeWith(CloseNormal, "")
			return ""
		}
	}
	srv.log.Warnf("dev room closing code=%d: %s", CloseName, reason)
	sock.closeWith(CloseName, "name required")
	return ""
}

func (srv *Server) devSocket(w http.ResponseWriter, r *http.Request) {
	conn, err := srv.upgrader.Upgrade(w, r, nil)
	if err != nil {
		srv.log.Warnf("dev room: upgrade failed: %v", err)
		return
	}
	conn.SetReadLimit(4 << 20)

	sock := &socket{conn: conn}
	name := srv.awaitName(sock)
	if name == "" {
		waitClosed(sock)
		return
	}
	id := newDevID()
	// AMI-58: the same process-wide cap as /ws/call, taken once the name has arrived.
	if !srv.slots.Acquire(id) {
		srv.log.Warnf("dev room closing code=%d: %s", CloseBusy, BusyReason)
		sock.closeWith(CloseBusy, BusyReason)
		waitClosed(sock)
		return
	}
	defer srv.slots.Release(id)
	srv.log.Infof("interview=%s dev room connected", id)
	srv.log.Infof("interview=%s bank=%s rubric=- (phase 1: no grading)", id, srv.bankPath)
	var il *logx.Interview
	if srv.set.InterviewLogs {
		il, err = logx.OpenInterview(srv.set.LogDir, id)
		if err != nil {
			srv.log.Warnf("interview=%s no interview log: %v", id, err)
			il = nil
		}
	}
	defer il.Close()
	clock, err := call.NewClock(srv.set.InactivityWarnS, srv.set.InactivityCancelS, nil)
	if err != nil {
		srv.log.Errorf("interview=%s %v", id, err)
		sock.closeWith(1011, "internal error")
		return
	}
	c := call.New(id, "dev", il, clock)
	brain, err := interview.NewDevBrain(srv.bank, name, c.Log("brain"))
	if err != nil {
		srv.log.Errorf("interview=%s %v", id, err)
		sock.closeWith(1011, "internal error")
		return
	}
	bridge := live.NewBridge(c, srv.set, srv.connect)
	srv.runSession(sock, c, bridge, brain, devHooks{call: c, db: c.Log("db")}, true)
}

// waitClosed lets the client answer our close frame before the handler returns: it reads
// until the connection reports its end (the close, a timeout or a reset; any of them is the end).
func waitClosed(sock *socket) {
	_ = sock.conn.SetReadDeadline(time.Now().Add(time.Second)) // a broken conn ends the read at once
	for {
		if _, _, err := sock.conn.ReadMessage(); err != nil {
			return
		}
	}
}

// devHooks log what /ws/call persists, and hand the report to the page (`report`, dev only).
type devHooks struct {
	call *call.Call
	db   *logx.Logger
}

func (h devHooks) OnStatus(id, status string, ended bool) {
	h.db.Infof("interview=%s status=%s ended=%s (not persisted)", id, status, pyBool(ended))
}

func (h devHooks) OnReport(report call.Msg) {
	h.db.Infof("interview=%s report overall=%v (not persisted)", h.call.ID, report.Get("overall_score"))
	h.call.Send(call.Ev("report", "report", report))
}

func pyBool(v bool) string {
	if v {
		return "True"
	}
	return "False"
}

// StartupLines are the settings logged at startup (netconfig.startup_checks), never values of
// credentials.
func StartupLines(s config.Settings, ice []netconfig.IceServer) []string {
	on := func(v bool) string {
		if v {
			return "on"
		}
		return "off"
	}
	env := strings.TrimSpace(s.Env)
	if s.Production() {
		env = "production"
	} else if env == "" {
		env = "development"
	}
	capText := "unlimited"
	if s.MaxConcurrentInterviews > 0 {
		capText = itoa(s.MaxConcurrentInterviews)
	}
	hosts := strings.Join(netconfig.Hosts(ice), ", ")
	if hosts == "" {
		hosts = "(none: host candidates only)"
	}
	logs := s.LogDir + "/interviews/"
	if !s.InterviewLogs {
		logs += " (off: INTERVIEW_LOGS=0)"
	}
	return []string{
		"env=" + env + " dev_room=" + on(s.DevRoom) + " lm_fake=" + on(s.LMFake) +
			" max_concurrent_interviews=" + capText + " live=" + s.LiveMode,
		"ice servers: " + hosts,
		"interview logs: " + logs,
	}
}

func itoa(n int) string {
	b, _ := json.Marshal(n)
	return string(b)
}
