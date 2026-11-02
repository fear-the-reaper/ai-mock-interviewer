package interview

import (
	"context"
	"fmt"
	"math"
	"path/filepath"
	"time"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// Timing constants of app/brain.py.
const (
	ConnectTimeout        = 20 * time.Second
	MaxLineReprompts      = 2
	MissedLineGrace       = 2 * time.Second
	RepromptWait          = 8 * time.Second
	FeedbackCompleteSlack = 5 * time.Second
)

// Bridge is what the loop needs from the Live bridge.
type Bridge interface {
	Connected() <-chan struct{}
	SendText(text string) error
	SendToolResponse(callID, say string, end bool) error
	Close()
	Snapshot() (turns []live.TurnEntry, offScript, doneAnswering int)
}

// Hooks receive the interview's results (the dev room logs them and sends the report).
type Hooks interface {
	OnStatus(id, status string, ended bool)
	OnReport(report call.Msg)
}

// Loop waits on the inbox with a timeout equal to the nearest deadline (the inactivity clock,
// the feedback line's completion, a re-prompt) and drives the Brain (InterviewLoop).
type Loop struct {
	call   *call.Call
	bridge Bridge
	brain  *DevBrain
	hooks  Hooks
	log    *logx.Logger
	t0     time.Time
	tm     timings

	words, chunks    int
	asked            time.Time
	ending, speaking bool
	lastTurn         int
	lastSpokeS       float64
	playbackPending  bool
	lineStarted      bool
	deliveredTurn    int // -1: none yet
	clockOff         bool
	feedbackStarted  bool
	feedbackReady    bool
	analysisDone     bool // the report exists (phase 1: as soon as the feedback stage starts)
	closingPlayed    bool
	feedbackSent     bool
	stageSent        string
	reportSaved      bool
	completeBy       time.Time
	lineReprompts    int
	forceRedeliver   bool
	wordsAtSend      int
	repromptBy       time.Time
	played           bool
	pending          *NextLine
	pendingSentAt    time.Time
	uncommitted      bool
	decidedWords     int
	decidedChunks    int
	answerS          []float64
	Report           call.Msg
}

// NewLoop wires the loop.
func NewLoop(c *call.Call, bridge Bridge, brain *DevBrain, hooks Hooks) *Loop {
	return &Loop{call: c, bridge: bridge, brain: brain, hooks: hooks, log: c.Log("brain"),
		deliveredTurn: -1, tm: timings{stages: call.Msg{}}}
}

func (l *Loop) now() time.Time { return l.call.Clock.Now() }

// Run drives the interview to its end status: COMPLETE, CANCELLED, ABORTED or FAILED. It
// sends `timings` and `ended` (and the summary file) before returning.
func (l *Loop) Run(ctx context.Context) string {
	l.t0 = time.Now()
	id := l.call.ID
	status := "FAILED"
	endedSent := false
	func() {
		defer func() {
			if r := recover(); r != nil {
				l.log.Errorf("loop interview=%s failed: %v", id, r)
				status = "FAILED"
			}
		}()
		l.log.Infof("loop interview=%s waiting for Live", id)
		select {
		case <-l.bridge.Connected():
		case <-time.After(ConnectTimeout):
			l.log.Errorf("loop interview=%s failed: Live did not connect in %s", id, ConnectTimeout)
			return
		case <-ctx.Done():
			status = "ABORTED"
			return
		}
		if err := l.bridge.SendText(live.BeginText); err != nil {
			l.log.Errorf("loop interview=%s failed: %v", id, err)
			return
		}
		l.progress()
		l.stageEvent()
		status = l.main(ctx)
	}()
	l.bridge.Close()
	if status != "COMPLETE" && l.clockOff {
		// BUGS.md #7: Python awaits the analysis here; phase 1's is done when it starts.
		if l.analysisDone {
			l.log.Infof("session ended (%s) after the analysis: the interview is COMPLETE", status)
			status = "COMPLETE"
		} else {
			l.log.Infof("session ended (%s) in the feedback stage without a report", status)
		}
	}
	if status != "COMPLETE" && !endedSent {
		l.call.Send(call.Ev("ended", "status", status))
		endedSent = true
		l.log.Infof("loop interview=%s ended status=%s (grading continues)", id, status)
	}
	l.finish(status)
	summary := l.summarise(status)
	timingsEv := append(call.Msg{{K: "event", V: "timings"}}, summary...)
	l.call.Send(timingsEv)
	if !endedSent {
		l.log.Infof("loop interview=%s ended status=%s", id, status)
		l.call.Send(call.Ev("ended", "status", status))
	}
	return status
}

func (l *Loop) finish(status string) {
	id := l.call.ID
	if status == "COMPLETE" {
		l.hooks.OnStatus(id, "ANALYZING", false)
		l.brain.Finish()
		if !l.reportSaved {
			l.Report = l.buildReport()
			l.hooks.OnReport(l.Report)
			l.reportSaved = true
		}
	}
	l.hooks.OnStatus(id, status, true)
}

func (l *Loop) summarise(status string) call.Msg {
	turns, _, done := l.bridge.Snapshot()
	s := l.summary(status, turns, done, time.Since(l.t0).Milliseconds())
	s = append(s, call.KV{K: "config", V: call.Msg{
		{K: "live_mode", V: "phase-1 dev room"}, {K: "staged", V: l.brain.Staged()},
	}})
	l.log.Infof("timings interview=%s status=%s\n%s", l.call.ID, status, formatBlock(s))
	il := l.call.IL
	clientLog, present := "", false
	if il != nil {
		clientLog = filepath.Base(il.ClientLogPath)
		present = fileExists(il.ClientLogPath)
	}
	s = append(s, call.KV{K: "client", V: l.call.Conn.Summary(clientLog, present)})
	if il != nil {
		s = append(s, call.KV{K: "log_file", V: il.Path})
		if err := il.WriteSummary(s); err != nil {
			l.log.Warnf("could not write interview files: %v", err)
		}
		reportName := "-"
		if l.Report != nil {
			if err := il.WriteReport(l.Report); err == nil {
				reportName = filepath.Base(il.ReportPath)
			}
		}
		l.log.Infof("interview=%s summary %s report %s", l.call.ID, filepath.Base(il.SummaryPath), reportName)
	}
	return s
}

// buildReport is phase 1's placeholder report (no grading): the shape's top level with the
// fake score, for the dev page's `report` event and the report file.
func (l *Loop) buildReport() call.Msg {
	return call.Msg{
		{K: "interview_id", V: l.call.ID},
		{K: "overall_score", V: FakeScore},
		{K: "criteria", V: call.Msg{}},
		{K: "questions", V: []any{}},
		{K: "analysis", V: call.Msg{{K: "summary", V: "fake summary"}, {K: "spoken_feedback", V: FakeFeedback}}},
		{K: "prompt_version", V: "phase-1-fake"},
		{K: "session_id", V: l.call.ID},
	}
}

func (l *Loop) main(ctx context.Context) string {
	clock := l.call.Clock
	timer := time.NewTimer(time.Hour)
	defer timer.Stop()
	for {
		wait, kind := l.nextDeadline()
		var ev call.Event
		if wait >= 0 {
			if !timer.Stop() {
				select {
				case <-timer.C:
				default:
				}
			}
			timer.Reset(wait)
			select {
			case ev = <-l.call.Inbox:
			case <-timer.C:
				switch kind {
				case "complete":
					l.log.Warnf("no playback_done for the feedback line: completing")
					return "COMPLETE"
				case "reprompt":
					if r := l.repromptDue(); r != "" {
						return r
					}
				default:
					if r := l.deadline(); r != "" {
						return r
					}
				}
				continue
			case <-ctx.Done():
				return "ABORTED"
			}
		} else {
			select {
			case ev = <-l.call.Inbox:
			case <-ctx.Done():
				return "ABORTED"
			}
		}
		switch e := ev.(type) {
		case call.ToolCall:
			l.toolCall(e)
		case call.InputTranscript:
			l.words += len(splitWords(e.Text))
			l.chunks++
			clock.Reset()
			l.log.Debugf("transcript words=%d clock reset", l.words)
			l.dropUnspokenNudge("transcription arrived")
		case call.MicActivity:
			clock.Reset() // the candidate is (still) talking; the transcript comes only at the end
			l.log.Debugf("mic activity rms=%.3f: clock reset", e.RMS)
		case call.SpeechStarted:
			if l.speaking {
				l.lineStarted = true
				l.repromptBy = time.Time{}
			}
			l.commitPending(fmt.Sprintf("line started being spoken (turn %d)", e.Turn))
		case call.TurnComplete:
			if r := l.turnComplete(e); r != "" {
				return r
			}
		case call.PlaybackDone:
			if r := l.onPlaybackDone(e); r != "" {
				return r
			}
		case call.FeedbackReady:
			l.feedbackReady = true
			l.saveReportEarly()
			l.sendFeedbackReady()
		case call.ClientEnd:
			l.log.Infof("client ended (ClientEnd)")
			return "ABORTED"
		case call.SocketClosed:
			l.log.Infof("client ended (SocketClosed)")
			return "ABORTED"
		case call.LiveError:
			l.log.Errorf("live error: %v", e.Err)
			return "FAILED"
		}
		l.stageEvent()
		l.maybeStartFeedback()
	}
}

func (l *Loop) turnComplete(e call.TurnComplete) string {
	if e.Delivered && l.uncommitted {
		// No SpeechStarted came: commit at the turn's end, and reset the answer.
		l.call.ClearAnswer()
		l.commitPending(fmt.Sprintf("spoken turn %d ended", e.Turn))
		l.maybeStartFeedback()
	}
	switch {
	case e.Delivered:
		l.speaking = false
		l.pending = nil
		l.lineStarted = false
		l.deliveredTurn = e.Turn
		l.lastTurn, l.lastSpokeS = e.Turn, e.SpokeS
		l.repromptBy = time.Time{}
		if e.Interrupted && (l.clockOff || l.ending) {
			l.log.Infof("final-stage line %d interrupted: treated as heard", e.Turn)
			if r := l.playbackDone(); r != "" {
				return r
			}
		} else if l.ending {
			l.completeBy = l.now().Add(time.Duration(e.SpokeS*float64(time.Second)) + FeedbackCompleteSlack)
		}
		if l.playbackPending {
			l.playbackPending = false
			if r := l.playbackDone(); r != "" {
				return r
			}
		}
	case e.MissedLine && l.speaking && l.pending != nil:
		l.lineMissed(e)
	case e.Spoke:
		l.log.Infof("turn %d was an acknowledgement %s (line pending=%v): state and clock unchanged",
			e.Turn, logQuote(e.OutputTranscript), pyBool(l.speaking))
	}
	return ""
}

func (l *Loop) onPlaybackDone(e call.PlaybackDone) string {
	switch {
	case e.HasTurn && l.deliveredTurn >= 0 && e.Turn < l.deliveredTurn:
		l.log.Debugf("playback_done for turn %d (before the line's turn %d) ignored", e.Turn, l.deliveredTurn)
	case l.speaking:
		if !e.HasTurn && l.lineStarted {
			l.playbackPending = true
			l.log.Debugf("playback_done before the spoken turn ended: deferred")
		} else {
			who := "the client"
			if e.HasTurn {
				who = fmt.Sprintf("turn %d", e.Turn)
			}
			l.log.Infof("playback_done for %s while the line is pending: acknowledgement, ignored", who)
		}
	case l.call.Clock.Running():
		l.log.Debugf("duplicate playback_done ignored")
	default:
		return l.playbackDone()
	}
	return ""
}

// playbackDone: the candidate has heard the whole line; start (or resume) the clock.
func (l *Loop) playbackDone() string {
	clock := l.call.Clock
	l.asked = l.now()
	l.played = true
	spoke := fmt.Sprintf("%.1fs", l.lastSpokeS)
	if l.ending {
		l.call.SetState(call.Listening, "turn", l.lastTurn, "spoke", spoke)
		return "COMPLETE"
	}
	if l.clockOff {
		// Feedback stage: the closing line was heard; no clock, the interviewer is "thinking".
		l.call.SetState(call.Thinking, "turn", l.lastTurn, "reason", "preparing feedback")
		if !l.closingPlayed {
			l.closingPlayed = true
			l.log.Infof("closing line played: waiting for the feedback")
			l.sendFeedbackReady()
		}
		return ""
	}
	l.call.SetState(call.Listening, "turn", l.lastTurn, "spoke", spoke)
	clock.Start()
	l.log.Debugf("playback_done: clock running, elapsed=%.1fs", clock.Elapsed())
	return ""
}

func (l *Loop) nextDeadline() (time.Duration, string) {
	best, kind := time.Duration(-1), "clock"
	if left, ok := l.call.Clock.TimeLeft(); ok {
		best = left
	}
	now := l.now()
	for _, d := range []struct {
		at   time.Time
		kind string
	}{{l.completeBy, "complete"}, {l.repromptBy, "reprompt"}} {
		if d.at.IsZero() {
			continue
		}
		left := max(0, d.at.Sub(now))
		if best < 0 || left < best {
			best, kind = left, d.kind
		}
	}
	return best, kind
}

func (l *Loop) lineMissed(e call.TurnComplete) {
	l.lineStarted = false
	l.playbackPending = false
	l.repromptBy = l.now().Add(MissedLineGrace)
	l.log.Warnf("line not spoken in turn %d (heard %s): re-prompting in %.1fs unless it starts "+
		"(re-prompts so far %d/%d)", e.Turn, logQuote(e.OutputTranscript), MissedLineGrace.Seconds(),
		l.lineReprompts, MaxLineReprompts)
}

func (l *Loop) repromptDue() string {
	l.repromptBy = time.Time{}
	if !l.speaking || l.pending == nil || l.lineStarted {
		return ""
	}
	if l.lineReprompts < MaxLineReprompts {
		l.lineReprompts++
		l.forceRedeliver = true
		l.repromptBy = l.now().Add(RepromptWait)
		l.log.Warnf("pending line still unspoken: re-prompting Live (%d/%d) with %s: %s", l.lineReprompts,
			MaxLineReprompts, logQuote(live.RepromptText), logQuote(l.pending.Say))
		l.tm.lineReprompts++
		if err := l.bridge.SendText(live.RepromptText); err != nil {
			l.log.Warnf("re-prompt not sent: %v", err)
		}
		return ""
	}
	l.log.Warnf("line never spoken after %d re-prompts: continuing as if heard: %s", MaxLineReprompts,
		logQuote(l.pending.Say))
	l.tm.linesGivenUp++
	l.forceRedeliver = false
	l.commitPending("line given up after re-prompts")
	l.speaking = false
	l.pending = nil
	l.lineStarted = false
	l.maybeStartFeedback()
	return l.playbackDone()
}

func (l *Loop) saveReportEarly() {
	if l.reportSaved {
		return
	}
	l.Report = l.buildReport()
	l.hooks.OnReport(l.Report)
	l.reportSaved = true
	l.log.Infof("report saved (analysis done; feedback still to be spoken)")
}

func (l *Loop) stageEvent() {
	stage := l.brain.Stage()
	if stage != "" && stage != l.stageSent {
		l.stageSent = stage
		l.tm.stages = append(l.tm.stages, call.KV{K: stage, V: time.Since(l.t0).Milliseconds()})
		l.log.Infof("stage event → %s", stage)
		l.call.Send(call.Ev("stage", "stage", stage))
	}
}

// maybeStartFeedback: once the closing decision is committed (ANALYZING), stop the clock and
// prepare the spoken feedback (phase 1: at once; the fake analysis has nothing to wait for).
func (l *Loop) maybeStartFeedback() {
	if !l.brain.Staged() || l.feedbackStarted || !l.brain.Analyzing() {
		return
	}
	l.feedbackStarted = true
	l.analysisDone = true // the scripted Brain's report needs no model call
	l.clockOff = true
	l.call.Clock.Stop()
	l.log.Infof("feedback stage: clock off; preparing the spoken feedback")
	go l.call.Put(call.FeedbackReady{})
}

func (l *Loop) sendFeedbackReady() {
	if l.feedbackSent || !l.feedbackReady || !l.closingPlayed {
		return
	}
	l.feedbackSent = true
	l.log.Infof("sending %s", logQuote(live.FeedbackReadyText))
	if err := l.bridge.SendText(live.FeedbackReadyText); err != nil {
		l.log.Warnf("%s not sent: %v", logQuote(live.FeedbackReadyText), err)
	}
}

func (l *Loop) toolCall(ev call.ToolCall) {
	clock := l.call.Clock
	clock.Pause() // next_line running / Live about to speak
	l.call.SetState(call.Thinking, "reason", "next_line")
	if !ev.Nudge && l.pendingIsNudge() && l.words > 0 {
		l.log.Infof("next_line with %d transcribed words while the nudge is pending: dropping the nudge "+
			"and judging the answer", l.words)
		l.pending, l.speaking, l.lineStarted = nil, false, false
	}
	if !ev.Nudge && l.uncommitted && l.words > l.decidedWords {
		// AMI-27: Live split one answer into two utterances; judge the whole again.
		say := ""
		if l.pending != nil {
			say = l.pending.Say
		}
		l.log.Infof("re-judging: %d new words since pending decision %s", l.words-l.decidedWords, logQuote(say))
		l.brain.DiscardPending("new words arrived before the line was spoken")
		l.tm.rejudges++
		l.uncommitted = false
		l.pending, l.speaking, l.lineStarted, l.ending = nil, false, false, false
	}
	if !ev.Nudge && l.forceRedeliver && l.pending == nil {
		l.forceRedeliver = false
		if l.words <= l.wordsAtSend {
			l.log.Infof("next_line after a re-prompt, but the line was already spoken: empty say")
			l.send(ev.ID, NextLine{Kind: "empty"}, true)
			if l.played {
				l.afterEmptySay()
			}
			return
		}
	}
	if !ev.Nudge && l.pending != nil {
		switch l.duplicateBranch(ev.State) {
		case "redeliver":
			l.tm.redeliveries++
			if !l.repromptBy.IsZero() {
				l.repromptBy = l.now().Add(RepromptWait)
			}
			l.send(ev.ID, *l.pending, true)
			return
		case "silence":
			l.tm.duplicatesSilenced++
			l.send(ev.ID, NextLine{Kind: "empty"}, true)
			if ev.State == call.Saying {
				l.call.SetState(call.Saying, "reason", "duplicate next_line")
			}
			return
		}
	}
	words := l.words
	answerS := l.call.AnswerSeconds()
	t0 := time.Now()
	nl := l.brain.NextLine(words, ev.Nudge)
	if words > 0 || l.brain.HasPendingDecision() {
		l.tm.brainWaitMS = append(l.tm.brainWaitMS, float64(time.Since(t0).Microseconds())/1000)
		l.answerS = append(l.answerS, answerS)
	}
	if !ev.Nudge && l.brain.HasPendingDecision() {
		// Keep the answer until the decision commits: a split answer is re-judged whole.
		l.uncommitted = true
		l.decidedWords, l.decidedChunks = words, l.chunks
	} else {
		if !ev.Nudge {
			l.uncommitted = false
		}
		if words > 0 {
			l.call.ClearAnswer()
			l.words, l.chunks = 0, 0
		}
	}
	l.send(ev.ID, nl, false)
	if nl.Say != "" {
		l.speaking = true
		l.playbackPending, l.lineStarted = false, false
		l.lineReprompts = 0
		l.forceRedeliver = false
		l.repromptBy = time.Time{}
		l.played = false
		l.wordsAtSend = l.words
		if !ev.Nudge || l.pending == nil { // a nudge never replaces a pending line
			line := nl
			l.pending = &line
			l.pendingSentAt = l.now()
		}
	}
	if nl.End {
		l.ending = true
	} else if nl.Say == "" {
		l.afterEmptySay()
	}
	l.progress()
}

func (l *Loop) afterEmptySay() {
	if l.clockOff {
		l.call.SetState(call.Thinking, "reason", "preparing feedback")
		return
	}
	l.call.SetState(call.Listening, "reason", "empty say")
	if l.call.Clock.Started() {
		l.call.Clock.Start()
	}
}

func (l *Loop) commitPending(why string) {
	if !l.uncommitted {
		return
	}
	l.uncommitted = false
	l.brain.CommitPending()
	// Words transcribed after the decision were heard after it: they start the next answer.
	l.words = max(0, l.words-l.decidedWords)
	l.chunks = max(0, l.chunks-l.decidedChunks)
	l.wordsAtSend = max(0, l.wordsAtSend-l.decidedWords)
	l.decidedWords, l.decidedChunks = 0, 0
	l.log.Debugf("decision committed: %s", why)
	l.progress()
}

func (l *Loop) pendingIsNudge() bool {
	return l.pending != nil && (l.pending.Kind == "nudge" || l.pending.Say == NudgeLine)
}

func (l *Loop) dropUnspokenNudge(why string) {
	if l.pendingIsNudge() && l.speaking && l.call.State() != call.Saying {
		l.log.Infof("pending nudge dropped: %s", why)
		l.pending, l.speaking, l.lineStarted = nil, false, false
	}
}

// duplicateBranch is the state-driven next_line while a line is pending or being spoken.
func (l *Loop) duplicateBranch(state call.State) string {
	if l.forceRedeliver && l.words <= l.wordsAtSend {
		l.forceRedeliver = false
		l.log.Infof("next_line after a re-prompt: re-delivering pending say %s", logQuote(l.pending.Say))
		return "redeliver"
	}
	switch state {
	case call.Thinking:
		l.log.Infof("duplicate next_line while THINKING %.1fs after the response: re-delivering the same say %s",
			l.now().Sub(l.pendingSentAt).Seconds(), logQuote(l.pending.Say))
		return "redeliver"
	case call.Saying:
		if l.words > 0 {
			l.log.Infof("next_line while SAYING with %d transcribed words: treating as a new answer", l.words)
			return "brain"
		}
		l.log.Infof("duplicate next_line while SAYING and nothing transcribed: empty say so %s is spoken once",
			logQuote(l.pending.Say))
		return "silence"
	}
	return "brain"
}

func (l *Loop) send(callID string, nl NextLine, redelivered bool) {
	if err := l.bridge.SendToolResponse(callID, nl.Say, nl.End); err != nil {
		l.log.Warnf("tool response not sent: %v", err)
	}
	kind := nl.Kind
	if kind == "" {
		kind = "question"
	}
	l.call.Send(call.Ev("say", "text", nl.Say, "kind", kind, "redelivered", redelivered))
}

func (l *Loop) deadline() string {
	clock := l.call.Clock
	if !clock.IsNudged() {
		clock.SetNudged(true)
		left := math.Round(clock.SecondsToCancel()*10) / 10
		l.log.Warnf("silent %.0fs: nudging, %vs to cancel", clock.Elapsed(), left)
		l.call.Send(call.Ev("inactivity_warning", "seconds_left", left))
		if err := l.bridge.SendText(live.SilentText); err != nil {
			l.log.Warnf("nudge not sent: %v", err)
		}
		return ""
	}
	l.log.Warnf("silent %.0fs total: cancelling", clock.Elapsed())
	return "CANCELLED"
}

func (l *Loop) progress() {
	pos, total := l.brain.Progress()
	l.call.Send(call.Ev("progress", "position", pos, "total", total))
}
