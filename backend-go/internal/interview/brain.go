// Package interview is phase 1's minimal interview for the dev room: a scripted Brain with the
// Python fake LM's lines (backend/tests/fakes/lm.py) on the dev bank's intro → questions →
// closing → spoken feedback, and the loop that drives it (backend/app/brain.py InterviewLoop,
// the parts the media path needs). The real Brain (Check/Flow, grading, the analysis) is a
// later phase (PORT_PLAN.md).
package interview

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"regexp"
	"strings"
	"sync"
	"unicode/utf8"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// Lines the fake LM and the Brain speak.
const (
	NudgeLine    = "Take your time. Are you still there?"
	FakeFlowLine = "Okay. Next question: FAKE FLOW."
	// FakeScore is the overall score the Python fake grades give the dev rubric (every
	// criterion "missing from grader" → 1).
	FakeScore    = 1.0
	FakeFeedback = "Fake spoken feedback. Your full report is on screen now."
	nameMax      = 60
)

var numberWords = []string{"zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
	"nine", "ten", "eleven", "twelve"}

// Bank is the part of a question bank the dev room uses (samples/general-bank-v2.json).
type Bank struct {
	Title string `json:"title"`
	Intro *struct {
		Opening      string `json:"opening"`
		Question     string `json:"question"`
		MaxFollowups int    `json:"max_followups"`
	} `json:"intro"`
	Greeting  string `json:"greeting"`
	Closing   string `json:"closing"`
	Questions []struct {
		ID   string `json:"id"`
		Text string `json:"text"`
	} `json:"questions"`
}

// LoadBank reads and checks a bank file.
func LoadBank(path string) (*Bank, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	return ParseBank(raw, path)
}

// ParseBank checks a bank's JSON.
func ParseBank(raw []byte, where string) (*Bank, error) {
	var b Bank
	if err := json.Unmarshal(raw, &b); err != nil {
		return nil, fmt.Errorf("%s: %w", where, err)
	}
	if len(b.Questions) == 0 {
		return nil, fmt.Errorf("%s: a bank needs at least one question", where)
	}
	return &b, nil
}

// ValidName is a typed name trimmed to 1-60 characters, else "" (app/auth.py valid_name).
func ValidName(v any) string {
	s, ok := v.(string)
	if !ok {
		return ""
	}
	name := strings.TrimSpace(s)
	if n := utf8.RuneCountInString(name); n == 0 || n > nameMax {
		return ""
	}
	return name
}

var nonName = regexp.MustCompile(`[^\p{L}\p{N}_ '\-]`)

// FirstName is the spoken first name of a typed name (brain.first_name).
func FirstName(name string) string {
	parts := strings.Fields(strings.TrimSpace(nonName.ReplaceAllString(name, " ")))
	if len(parts) == 0 {
		return ""
	}
	r := []rune(parts[0])
	if len(r) > 40 {
		r = r[:40]
	}
	return string(r)
}

// Render fills {name_clause} (", Name" or nothing) and {question_count} (in words).
func Render(text, name string, count int) string {
	clause := ""
	if name != "" {
		clause = ", " + name
	}
	words := fmt.Sprint(count)
	if count >= 0 && count < len(numberWords) {
		words = numberWords[count]
	}
	return strings.NewReplacer("{name_clause}", clause, "{question_count}", words).Replace(text)
}

// NextLine is what the Brain says next.
type NextLine struct {
	Say  string
	End  bool
	Kind string // greeting | question | follow_up | clarify | nudge | closing | feedback | empty
}

// Brain states, as app/brain.py State.
const (
	stGreeting  = "GREETING"
	stIntro     = "INTRO"
	stSession   = "SESSION"
	stAnalyzing = "ANALYZING"
	stFeedback  = "FEEDBACK"
	stComplete  = "COMPLETE"
)

type decision struct {
	action string // done (intro) | move_on | close
}

// DevBrain is the scripted Brain: the fake LM's answers on a staged bank. A decision is pending
// until its line starts being spoken (AMI-27), then CommitPending applies it.
type DevBrain struct {
	bank     *Bank
	nameMu   sync.Mutex // SetCandidateName comes from the socket reader
	name     string
	log      *logx.Logger
	State    string
	stage    string
	position int // the question being asked (0 in the intro)
	pending  *decision
	// Decisions is one per judged answer (the summary's `decisions`).
	Decisions int
	Questions []QuestionRow
}

// QuestionRow is one row of the summary's `questions`.
type QuestionRow struct {
	QuestionID string  `json:"question_id"`
	Decisions  int     `json:"decisions"`
	FollowUps  int     `json:"follow_ups"`
	Clarifies  int     `json:"clarifies"`
	Score      float64 `json:"score"`
	Status     string  `json:"status"`
}

// NewDevBrain starts in GREETING; staged banks (with an intro) start in the intro stage.
func NewDevBrain(bank *Bank, candidateName string, log *logx.Logger) (*DevBrain, error) {
	if bank == nil {
		return nil, errors.New("no bank")
	}
	b := &DevBrain{bank: bank, name: FirstName(candidateName), log: log, State: stGreeting}
	if bank.Intro != nil {
		b.stage = "intro"
	}
	return b, nil
}

// Staged is true for banks with the intro and feedback stages.
func (b *DevBrain) Staged() bool { return b.bank.Intro != nil }

// Stage is "intro", "questions", "feedback" or "" (unstaged / done).
func (b *DevBrain) Stage() string { return b.stage }

// Progress is (position, total).
func (b *DevBrain) Progress() (int, int) { return b.position, len(b.bank.Questions) }

// HasPendingDecision reports whether a decision waits for its line to be spoken.
func (b *DevBrain) HasPendingDecision() bool { return b.pending != nil }

// Analyzing is true from the committed closing until the feedback line.
func (b *DevBrain) Analyzing() bool { return b.State == stAnalyzing }

func (b *DevBrain) setState(s string) {
	b.log.Infof("state %s→%s", b.State, s)
	b.State = s
}

func (b *DevBrain) setStage(s string) {
	old := b.stage
	b.stage = s
	shown := s
	if shown == "" {
		shown = "None"
	}
	b.log.Infof("stage %s→%s", old, shown)
}

// SetCandidateName takes the name from a later `hello` in the dev room.
func (b *DevBrain) SetCandidateName(name string) {
	b.nameMu.Lock()
	b.name = FirstName(name)
	b.nameMu.Unlock()
}

func (b *DevBrain) firstName() string {
	b.nameMu.Lock()
	defer b.nameMu.Unlock()
	return b.name
}

func (b *DevBrain) greeting() string {
	total := len(b.bank.Questions)
	if b.bank.Intro != nil {
		return Render(b.bank.Intro.Opening, b.firstName(), total) + " " + b.bank.Intro.Question
	}
	if b.bank.Greeting != "" {
		return Render(b.bank.Greeting, b.firstName(), total) + " " + b.bank.Questions[0].Text
	}
	return b.bank.Questions[0].Text
}

// NextLine is the Brain's next line for an answer (words heard) or a nudge.
func (b *DevBrain) NextLine(words int, nudge bool) NextLine {
	if nudge {
		b.log.Infof("nudge → %q", NudgeLine)
		return NextLine{Say: NudgeLine, Kind: "nudge"}
	}
	switch b.State {
	case stGreeting:
		if b.Staged() {
			b.setState(stIntro)
		} else {
			b.setState(stSession)
			b.position = 1
			b.log.Infof("open q=1/%d id=%s", len(b.bank.Questions), b.bank.Questions[0].ID)
		}
		line := b.greeting()
		b.log.Infof("intro greeting → %q", line)
		return NextLine{Say: line, Kind: "greeting"}
	case stIntro:
		b.Decisions++
		b.pending = &decision{action: "done"}
		b.log.Infof("intro words=%d action=done check=0ms flow=0ms reason='fake' say=%s", words,
			logQuote(FakeFlowLine))
		return NextLine{Say: FakeFlowLine, Kind: "question"}
	case stSession:
		b.Decisions++
		total := len(b.bank.Questions)
		if b.position < total {
			b.pending = &decision{action: "move_on"}
			b.log.Infof("q=%d/%d words=%d action=move_on relevant=True check=0ms flow=0ms reason='fake' say=%s",
				b.position, total, words, logQuote(FakeFlowLine))
			b.log.Infof("pending q=%s action=move_on until its line is spoken", b.bank.Questions[b.position-1].ID)
			return NextLine{Say: FakeFlowLine, Kind: "question"}
		}
		b.pending = &decision{action: "close"}
		closing := Render(b.bank.Closing, b.firstName(), total)
		b.log.Infof("q=%d/%d words=%d action=move_on (last question) say=%s", b.position, total, words,
			logQuote(closing))
		return NextLine{Say: closing, Kind: "closing"}
	case stAnalyzing, stFeedback:
		b.setState(stFeedback)
		line := fmt.Sprintf("Your overall score is %.1f out of 5. %s", FakeScore, FakeFeedback)
		b.log.Infof("feedback line → %q", line)
		return NextLine{Say: line, End: true, Kind: "feedback"}
	}
	return NextLine{Say: "", Kind: "empty"}
}

// DiscardPending drops an unspoken decision (a split answer is judged again whole).
func (b *DevBrain) DiscardPending(why string) {
	if b.pending != nil {
		b.log.Infof("pending decision %s discarded: %s", b.pending.action, why)
		b.pending = nil
	}
}

// CommitPending applies the decision whose line started being spoken.
func (b *DevBrain) CommitPending() {
	d := b.pending
	if d == nil {
		return
	}
	b.pending = nil
	total := len(b.bank.Questions)
	switch d.action {
	case "done":
		b.setState(stSession)
		b.setStage("questions")
		b.position = 1
		b.log.Infof("open q=1/%d id=%s", total, b.bank.Questions[0].ID)
		b.log.Infof("commit intro action=done (line being spoken)")
	case "move_on":
		q := b.bank.Questions[b.position-1]
		b.closeQuestion(q.ID)
		b.position++
		b.log.Infof("open q=%d/%d id=%s", b.position, total, b.bank.Questions[b.position-1].ID)
		b.log.Infof("commit q=%s action=move_on (line being spoken); now q=%d/%d", q.ID, b.position, total)
	case "close":
		q := b.bank.Questions[b.position-1]
		b.closeQuestion(q.ID)
		b.setState(stAnalyzing)
		if b.Staged() {
			b.setStage("feedback")
		}
		b.log.Infof("commit q=%s action=move_on (line being spoken): closing", q.ID)
	}
}

func (b *DevBrain) closeQuestion(id string) {
	b.log.Infof("close q=%s kept_answers=1 followups=0 grading skipped (phase 1: no grading)", id)
	b.Questions = append(b.Questions, QuestionRow{QuestionID: id, Decisions: 1, Score: FakeScore, Status: "ungraded"})
}

// Finish marks the interview complete (the feedback line was heard).
func (b *DevBrain) Finish() {
	b.setState(stComplete)
	if b.stage != "" {
		b.setStage("")
	}
}

func logQuote(s string) string {
	if strings.Contains(s, "'") && !strings.Contains(s, `"`) {
		return `"` + s + `"`
	}
	return "'" + s + "'"
}
