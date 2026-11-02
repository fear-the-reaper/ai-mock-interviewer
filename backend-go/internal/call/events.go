package call

import "time"

// State is the interviewer's speaking state, mirrored to the client as {event:"state"}.
type State string

// The three speaking states.
const (
	Listening State = "listening" // waiting for the candidate
	Thinking  State = "thinking"  // next_line in flight
	Saying    State = "saying"    // approved audio being forwarded / played
)

// Event is what the Live bridge, the transports and the client put on the loop's inbox
// (backend/app/call.py's Event union).
type Event interface{ isEvent() }

// ToolCall is Live calling next_line. Nudge is true when it followed the "[silent 60s]" turn;
// State is the interviewer state when Live called (the loop branches on it).
type ToolCall struct {
	ID    string
	Nudge bool
	State State
}

// InputTranscript is a non-empty chunk of Live's input transcription.
type InputTranscript struct {
	Text string
	At   time.Time
}

// MicActivity is raw mic energy above the threshold (at most one a second).
type MicActivity struct {
	At  time.Time
	RMS float64
}

// SpeechStarted reports that the first approved audio of the latest line was forwarded.
type SpeechStarted struct{ Turn int }

// TurnComplete reports that Live's turn ended (normally or interrupted).
type TurnComplete struct {
	OutputTranscript string
	Spoke            bool
	Turn             int
	SpokeS           float64
	Delivered        bool
	Interrupted      bool
	MissedLine       bool
}

// PlaybackDone reports that the candidate has heard a turn's audio. HasTurn is false when a client reported
// it (WebSocket audio), which cannot tell an acknowledgement from the line.
type PlaybackDone struct {
	Turn    int
	HasTurn bool
}

// ClientEnd is the page's End / Leave button.
type ClientEnd struct{}

// SocketClosed reports that the WebSocket closed.
type SocketClosed struct{}

// LiveError reports that the Live session failed for good.
type LiveError struct{ Err error }

// FeedbackReady reports that the spoken feedback is prepared.
type FeedbackReady struct{}

func (ToolCall) isEvent()        {}
func (InputTranscript) isEvent() {}
func (MicActivity) isEvent()     {}
func (SpeechStarted) isEvent()   {}
func (TurnComplete) isEvent()    {}
func (PlaybackDone) isEvent()    {}
func (ClientEnd) isEvent()       {}
func (SocketClosed) isEvent()    {}
func (LiveError) isEvent()       {}
func (FeedbackReady) isEvent()   {}
