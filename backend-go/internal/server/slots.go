package server

import (
	"fmt"
	"sync"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// Close codes and reasons of the client protocol.
const (
	CloseNormal = 1000
	CloseName   = 4422 // dev room: no `hello` with a name
	CloseBusy   = 4429 // AMI-58: interviewer busy
	BusyReason  = "interviewer busy"
)

// Slots is the process-wide cap on simultaneous interviews (MAX_CONCURRENT_INTERVIEWS, 0 = off),
// shared by every interview route (app/slots.py). Acquire checks and counts under one lock.
type Slots struct {
	mu    sync.Mutex
	inUse int
	cap   int
	log   *logx.Logger
}

// NewSlots with the cap (0 = unlimited).
func NewSlots(limit int) *Slots { return &Slots{cap: max(0, limit), log: logx.New("ws")} }

func (s *Slots) usage() string {
	if s.cap == 0 {
		return fmt.Sprintf("%d/unlimited", s.inUse)
	}
	return fmt.Sprintf("%d/%d", s.inUse, s.cap)
}

// Acquire takes a slot; false (nothing taken) when the cap is reached.
func (s *Slots) Acquire(id string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.cap > 0 && s.inUse >= s.cap {
		s.log.Warnf("interview=%s refused: interviewer busy (%s in use)", id, s.usage())
		return false
	}
	s.inUse++
	s.log.Infof("interview=%s slot taken (%s in use)", id, s.usage())
	return true
}

// Release gives the slot back; never below zero.
func (s *Slots) Release(id string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.inUse = max(0, s.inUse-1)
	s.log.Infof("interview=%s slot released (%s in use)", id, s.usage())
}

// InUse is the number of interviews running.
func (s *Slots) InUse() int { s.mu.Lock(); defer s.mu.Unlock(); return s.inUse }
