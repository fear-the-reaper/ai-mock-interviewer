package server

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sync"
	"time"

	"github.com/gorilla/websocket"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/interview"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/rtc"
)

const writeWait = 10 * time.Second

// socket wraps the connection with its close state.
type socket struct {
	conn      *websocket.Conn
	mu        sync.Mutex
	closed    bool
	closeCode int
}

// closeWith sends a close frame (code, reason) and closes the connection once.
func (s *socket) closeWith(code int, reason string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return false
	}
	s.closed = true
	s.closeCode = code
	// A failed close frame means the peer is gone already; the TCP close below still runs.
	_ = s.conn.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(code, reason),
		time.Now().Add(time.Second))
	// Give the client a moment to answer the close, then drop the TCP connection.
	go func() {
		time.Sleep(500 * time.Millisecond)
		_ = s.conn.Close() // after the close frame: nothing left to report
	}()
	return true
}

func (s *socket) markClosedByPeer() {
	s.mu.Lock()
	s.closed = true
	s.mu.Unlock()
}

func (s *socket) isClosed() bool { s.mu.Lock(); defer s.mu.Unlock(); return s.closed }

// runSession runs one interview over one socket: reader, writer, the Live bridge and the loop
// (routes/_session.py run_session). It returns once the loop ended, `to_client` was flushed (so
// `ended` reached the browser) and the socket was closed with 1000.
func (srv *Server) runSession(sock *socket, c *call.Call, bridge *live.Bridge, brain *interview.DevBrain,
	hooks interview.Hooks, announceLog bool,
) string {
	wsLog := c.Log("ws")
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	if announceLog && c.IL != nil {
		c.Send(call.Ev("log_file", "path", c.IL.Path))
	}
	var peerMu sync.Mutex
	var peer *rtc.Peer
	writerDone := make(chan struct{})
	stopWriter := make(chan struct{})
	go func() {
		defer close(writerDone)
		srv.writer(sock, c, wsLog, stopWriter)
	}()
	go srv.reader(sock, c, brain, wsLog, &peerMu, &peer)
	bridgeDone := make(chan struct{})
	go func() {
		defer close(bridgeDone)
		bridge.Run(ctx)
	}()
	loop := interview.NewLoop(c, bridge, brain, hooks)
	status := loop.Run(ctx)
	c.Flush(5 * time.Second)
	c.End() // late sends (a playback_done timer, the reader) now return at once
	cancel()
	<-bridgeDone
	peerMu.Lock()
	if peer != nil {
		peer.Close()
	}
	peerMu.Unlock()
	closedBy := "the client"
	if sock.closeWith(CloseNormal, "") {
		closedBy = "the server (code=1000)"
	}
	close(stopWriter)
	<-writerDone
	c.CloseOutbox()
	wsLog.Infof("interview=%s session closed status=%s by %s after %dms pings=%d", c.ID, status, closedBy,
		c.Conn.SinceConnect(), c.Conn.PingCount())
	return status
}

func (srv *Server) writer(sock *socket, c *call.Call, log *logx.Logger, stop <-chan struct{}) {
	for {
		var item any
		select {
		case item = <-c.Outbox():
		case <-stop:
			// Drain what is left so Flush's waiters return.
			for {
				select {
				case <-c.Outbox():
					c.ItemDone()
				default:
					return
				}
			}
		}
		var err error
		switch v := item.(type) {
		case []byte:
			if !sock.isClosed() {
				// A deadline that can't be set means a broken conn; the write reports it.
				_ = sock.conn.SetWriteDeadline(time.Now().Add(writeWait))
				err = sock.conn.WriteMessage(websocket.BinaryMessage, v)
			}
		case call.Msg:
			switch ev := v.Event(); ev {
			case "report", "timings", "answer":
				log.Infof("interview=%s → {'event': %s}", c.ID, call.PyRepr(ev))
			default:
				log.Infof("interview=%s → %s", c.ID, v.Repr())
			}
			var b []byte
			b, err = call.Encode(v)
			if err == nil && !sock.isClosed() {
				_ = sock.conn.SetWriteDeadline(time.Now().Add(writeWait))
				err = sock.conn.WriteMessage(websocket.TextMessage, b)
			}
		}
		if err != nil { // socket gone: drop, keep draining so Flush returns
			log.Debugf("interview=%s send failed: %v", c.ID, err)
		}
		c.ItemDone()
	}
}

// reader runs until the socket closes (the client's close, or runSession's closeWith).
func (srv *Server) reader(sock *socket, c *call.Call, brain *interview.DevBrain,
	log *logx.Logger, peerMu *sync.Mutex, peer **rtc.Peer,
) {
	audioChunks := 0
	binaryWarned := false
	for {
		mt, data, err := sock.conn.ReadMessage()
		if err != nil {
			code, reason := "-", ""
			var ce *websocket.CloseError
			if errors.As(err, &ce) {
				code, reason = fmt.Sprint(ce.Code), ce.Text
			}
			if !sock.isClosed() {
				sock.markClosedByPeer()
				log.Infof("interview=%s socket closed by client code=%s reason=%s after %dms "+
					"(audio_chunks=%d pings=%d)", c.ID, code, call.PyRepr(reason), c.Conn.SinceConnect(),
					audioChunks, c.Conn.PingCount())
			}
			c.Put(call.SocketClosed{})
			return
		}
		if mt == websocket.BinaryMessage {
			audioChunks++
			if c.Transport() == "rtc" {
				if !binaryWarned {
					binaryWarned = true
					log.Warnf("interview=%s binary frame ignored: audio travels over WebRTC", c.ID)
				}
				continue
			}
			if line := c.MicReceived(len(data)); line != "" {
				log.Infof("interview=%s %s", c.ID, line)
			}
			c.PutMic(call.MicChunk{PCM: data})
			continue
		}
		var ev map[string]any
		if err := json.Unmarshal(data, &ev); err != nil {
			log.Warnf("interview=%s bad JSON frame ignored", c.ID)
			continue
		}
		kind, _ := ev["event"].(string)
		if kind == "ping" {
			// AMI-55: the client's keep-alive every 25 s; no reply, debug only.
			n := c.Conn.AddPing()
			log.Debugf("interview=%s ← ping (%d)", c.ID, n)
			continue
		}
		log.Infof("interview=%s ← %s", c.ID, kind)
		switch kind {
		case "offer":
			peerMu.Lock()
			exists := *peer != nil
			peerMu.Unlock()
			if exists {
				log.Warnf("interview=%s second offer ignored", c.ID)
				continue
			}
			p, err := rtc.NewPeer(c, srv.ice)
			var sdpText string
			if err == nil {
				peerMu.Lock()
				*peer = p
				peerMu.Unlock()
				sdpOffer, _ := ev["sdp"].(string)
				sdpText, err = p.Answer(sdpOffer)
			}
			if err != nil { // bad SDP: tell the page, keep the session
				log.Errorf("interview=%s offer rejected: %v", c.ID, err)
				peerMu.Lock()
				if *peer != nil {
					(*peer).Close()
					*peer = nil
				}
				peerMu.Unlock()
				c.SetSink(nil)
				c.Send(call.Ev("error", "detail", "offer rejected: "+err.Error()))
				continue
			}
			c.Send(call.Ev("answer", "sdp", sdpText))
		case "ice":
			peerMu.Lock()
			p := *peer
			peerMu.Unlock()
			if p == nil {
				log.Warnf("interview=%s ice before offer ignored", c.ID)
				continue
			}
			cand, _ := ev["candidate"].(map[string]any)
			if cand == nil {
				cand = map[string]any{}
			}
			if err := p.AddICE(cand); err != nil {
				log.Warnf("interview=%s bad ice candidate ignored: %v", c.ID, err)
			}
		case "playback_done":
			if c.Transport() == "rtc" {
				log.Debugf("interview=%s client playback_done ignored: derived server-side over WebRTC", c.ID)
			} else {
				c.Put(call.PlaybackDone{})
			}
		case "end":
			c.Put(call.ClientEnd{})
		case "done_answering":
			// AMI-40: end the candidate's turn now, only while it is their turn.
			if st := c.State(); st == call.Listening {
				log.Infof("interview=%s done_answering: ending the candidate's turn", c.ID)
				c.PutMic(call.MicChunk{EndOfAnswer: true})
			} else {
				log.Infof("interview=%s done_answering ignored: interviewer is %s", c.ID, st)
			}
		case "hello":
			// Dev room: the candidate's name from the page's field. Never from a transcript.
			if name := interview.ValidName(ev["name"]); name != "" && brain != nil {
				brain.SetCandidateName(name)
			}
		case "auth":
			// already handled by the route (or not required in the dev room)
		default:
			log.Warnf("interview=%s unknown client event %s", c.ID, call.PyRepr(kind))
		}
	}
}
