package interview

import (
	"fmt"
	"math"
	"sort"
	"strings"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
)

// Stats is app/timings.py _stats: n, avg, median, p90, max (rounded half to even).
func Stats(xs []float64) call.Msg {
	if len(xs) == 0 {
		return call.Msg{{K: "n", V: 0}}
	}
	s := append([]float64(nil), xs...)
	sort.Float64s(s)
	sum := 0.0
	for _, x := range s {
		sum += x
	}
	p90 := s[min(len(s)-1, int(math.RoundToEven(0.9*float64(len(s)-1))))]
	var median float64
	if n := len(s); n%2 == 1 {
		median = s[n/2]
	} else {
		median = (s[n/2-1] + s[n/2]) / 2
	}
	r := func(v float64) int { return int(math.RoundToEven(v)) }
	return call.Msg{{K: "n", V: len(s)}, {K: "avg", V: r(sum / float64(len(s)))}, {K: "median", V: r(median)},
		{K: "p90", V: r(p90)}, {K: "max", V: r(s[len(s)-1])}}
}

func fmtStats(m call.Msg) string {
	if n, _ := m.Get("n").(int); n == 0 {
		return "n=0"
	}
	return fmt.Sprintf("avg=%vms median=%vms p90=%vms max=%vms n=%v", m.Get("avg"), m.Get("median"),
		m.Get("p90"), m.Get("max"), m.Get("n"))
}

// timings are what the loop counts for the summary (app/timings.py Timings, phase-1 subset).
type timings struct {
	brainWaitMS        []float64
	redeliveries       int
	duplicatesSilenced int
	rejudges           int
	lineReprompts      int
	linesGivenUp       int
	stages             call.Msg
}

// summary builds the summary dict with app/timings.py's keys, in its order. What phase 1 does
// not have (Check/Flow/grading/analysis, the transcript gate) is reported empty.
func (l *Loop) summary(status string, turns []live.TurnEntry, doneAnswering int, wallMS int64) call.Msg {
	tm := l.tm
	var eos, r2a []float64
	offScript, interrupted := 0, 0
	for _, t := range turns {
		if t.EosToToolMS != nil {
			eos = append(eos, *t.EosToToolMS)
		}
		if t.ResponseToAudioMS != nil {
			r2a = append(r2a, *t.ResponseToAudioMS)
		}
		if t.OffScript {
			offScript++
		}
		if t.Interrupted {
			interrupted++
		}
	}
	questions := make([]any, 0, len(l.brain.Questions))
	for _, q := range l.brain.Questions {
		questions = append(questions, call.Msg{{K: "question_id", V: q.QuestionID}, {K: "decisions", V: q.Decisions},
			{K: "follow_ups", V: q.FollowUps}, {K: "clarifies", V: q.Clarifies}, {K: "score", V: q.Score},
			{K: "status", V: q.Status}})
	}
	n0 := call.Msg{{K: "n", V: 0}}
	return call.Msg{
		{K: "interview_id", V: l.call.ID},
		{K: "status", V: status},
		{K: "decisions", V: l.brain.Decisions},
		{K: "brain_wait_ms", V: Stats(tm.brainWaitMS)},
		{K: "check_ms", V: n0},
		{K: "flow_ms", V: n0},
		{K: "check_thought_tokens", V: n0},
		{K: "check_prompt_tokens", V: n0},
		{K: "flow_thought_tokens", V: n0},
		{K: "flow_failures", V: 0},
		{K: "flow_deadline_hits", V: 0},
		{K: "check_failures", V: 0},
		{K: "grade_ms", V: n0},
		{K: "grade_failures", V: 0},
		{K: "analysis_ms", V: nil},
		{K: "analysis_input", V: call.Msg{}},
		{K: "analysis_failed", V: false},
		{K: "analysis_retry", V: nil},
		{K: "eos_to_tool_ms", V: Stats(eos)},
		{K: "gate_hold_ms", V: n0},
		{K: "gated_drops", V: 0},
		{K: "response_to_audio_ms", V: Stats(r2a)},
		{K: "audio_s_per_decision", V: l.audioPerDecision()},
		{K: "off_script_turns", V: offScript},
		{K: "interrupted_turns", V: interrupted},
		{K: "fidelity_min", V: nil},
		{K: "fidelity_avg", V: nil},
		{K: "redeliveries", V: tm.redeliveries},
		{K: "duplicates_silenced", V: tm.duplicatesSilenced},
		{K: "rejudges", V: tm.rejudges},
		{K: "line_reprompts", V: tm.lineReprompts},
		{K: "done_answering", V: doneAnswering},
		{K: "lines_given_up", V: tm.linesGivenUp},
		{K: "discarded_decisions", V: 0},
		{K: "inputs", V: call.Msg{{K: "check", V: call.Msg{}}, {K: "flow", V: call.Msg{}}}},
		{K: "turns", V: len(turns)},
		{K: "wall_ms", V: wallMS},
		{K: "questions", V: questions},
		{K: "stages", V: tm.stages},
		{K: "profile_fields", V: []string{"name"}},
		{K: "transitions", V: []any{}},
		{K: "echo_transcripts", V: 0},
		{K: "echo_only_turns", V: 0},
		{K: "echo_redeliveries", V: 0},
		{K: "rate_limited_429", V: 0},
		{K: "fallback_model_calls", V: 0},
		{K: "fallback_model_ok", V: 0},
	}
}

func (l *Loop) audioPerDecision() float64 {
	if len(l.answerS) == 0 {
		return 0
	}
	sum := 0.0
	for _, s := range l.answerS {
		sum += s
	}
	return math.RoundToEven(sum/float64(len(l.answerS))*10) / 10
}

// formatBlock is the log's timings block (Timings.format_block, phase-1 subset).
func formatBlock(s call.Msg) string {
	get := func(k string) any { return s.Get(k) }
	stats := func(k string) string { m, _ := get(k).(call.Msg); return fmtStats(m) }
	lines := []string{
		fmt.Sprintf("decisions=%v turns=%v wall=%vms", get("decisions"), get("turns"), get("wall_ms")),
		"brain wait (scripted dev Brain, phase 1): " + stats("brain_wait_ms"),
		"check / flow / grade / analysis: not in phase 1",
		"live eos→tool_call: " + stats("eos_to_tool_ms"),
		"tool_response→first audio: " + stats("response_to_audio_ms"),
		fmt.Sprintf("audio per decision: %vs; off_script=%v interrupted=%v redeliveries=%v duplicates_silenced=%v "+
			"rejudges=%v line_reprompts=%v lines_given_up=%v done_answering=%v", get("audio_s_per_decision"),
			get("off_script_turns"), get("interrupted_turns"), get("redeliveries"), get("duplicates_silenced"),
			get("rejudges"), get("line_reprompts"), get("lines_given_up"), get("done_answering")),
	}
	if qs, _ := get("questions").([]any); len(qs) > 0 {
		lines = append(lines, fmt.Sprintf("%-18s %9s %10s %9s %6s", "question", "decisions", "follow_ups", "clarifies", "score"))
		for _, q := range qs {
			m := q.(call.Msg)
			lines = append(lines, fmt.Sprintf("%-18v %9v %10v %9v %6v", m.Get("question_id"), m.Get("decisions"),
				m.Get("follow_ups"), m.Get("clarifies"), fmt.Sprintf("%.1f", m.Get("score"))))
		}
	}
	return strings.Join(lines, "\n")
}
