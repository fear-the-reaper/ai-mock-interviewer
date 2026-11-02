package call

import (
	"errors"
	"sync"
	"time"
)

// InactivityClock is owned by the interview loop; the bridge and the route only feed it through
// events (backend/app/call.py). Start on playback_done; pause while Live speaks or next_line
// runs; reset on any non-empty input transcription or mic energy; warn at WarnS; cancel at
// CancelS in total. Now is injectable for tests.
type InactivityClock struct {
	WarnS, CancelS float64
	Now            func() time.Time

	mu           sync.Mutex
	segmentStart *time.Time
	accumulated  float64
	started      bool
	Nudged       bool
}

// NewClock checks 0 < warn < cancel.
func NewClock(warnS, cancelS float64, now func() time.Time) (*InactivityClock, error) {
	if !(0 < warnS && warnS < cancelS) {
		return nil, errors.New("need 0 < warn_s < cancel_s")
	}
	if now == nil {
		now = time.Now
	}
	return &InactivityClock{WarnS: warnS, CancelS: cancelS, Now: now}, nil
}

// Started reports whether the clock was started (and not stopped) since the last Stop.
func (c *InactivityClock) Started() bool { c.mu.Lock(); defer c.mu.Unlock(); return c.started }

// Running reports whether the clock is counting now (started and not paused).
func (c *InactivityClock) Running() bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.segmentStart != nil
}

// Start starts the clock on playback_done, or resumes it if paused.
func (c *InactivityClock) Start() {
	c.mu.Lock()
	defer c.mu.Unlock()
	if !c.started {
		c.started, c.accumulated, c.Nudged = true, 0, false
	}
	if c.segmentStart == nil {
		t := c.Now()
		c.segmentStart = &t
	}
}

// Pause stops counting while Live speaks or next_line runs.
func (c *InactivityClock) Pause() {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.segmentStart != nil {
		c.accumulated += c.Now().Sub(*c.segmentStart).Seconds()
		c.segmentStart = nil
	}
}

// Reset goes back to zero on a non-empty input transcription or mic energy; running or
// paused stays as it is.
func (c *InactivityClock) Reset() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.accumulated, c.Nudged = 0, false
	if c.segmentStart != nil {
		t := c.Now()
		c.segmentStart = &t
	}
}

// Stop the clock entirely (feedback stage).
func (c *InactivityClock) Stop() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.started, c.segmentStart, c.accumulated, c.Nudged = false, nil, 0, false
}

func (c *InactivityClock) elapsedLocked() float64 {
	if !c.started {
		return 0
	}
	live := 0.0
	if c.segmentStart != nil {
		live = c.Now().Sub(*c.segmentStart).Seconds()
	}
	return c.accumulated + live
}

// Elapsed seconds counted so far.
func (c *InactivityClock) Elapsed() float64 {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.elapsedLocked()
}

// SecondsToCancel until the cancel deadline.
func (c *InactivityClock) SecondsToCancel() float64 {
	c.mu.Lock()
	defer c.mu.Unlock()
	return max(0, c.CancelS-c.elapsedLocked())
}

// SetNudged marks the warning as sent.
func (c *InactivityClock) SetNudged(v bool) { c.mu.Lock(); c.Nudged = v; c.mu.Unlock() }

// IsNudged reports whether the warning was sent.
func (c *InactivityClock) IsNudged() bool { c.mu.Lock(); defer c.mu.Unlock(); return c.Nudged }

// TimeLeft until the next deadline (warn, then cancel); ok=false while not running.
func (c *InactivityClock) TimeLeft() (time.Duration, bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.segmentStart == nil {
		return 0, false
	}
	target := c.WarnS
	if c.Nudged {
		target = c.CancelS
	}
	left := max(0, target-c.elapsedLocked())
	return time.Duration(left * float64(time.Second)), true
}
