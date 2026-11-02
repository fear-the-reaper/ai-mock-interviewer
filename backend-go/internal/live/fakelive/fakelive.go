// Package fakelive is a scripted stand-in for Gemini Live: tests/load/fake_live.py's behaviour,
// ported, so the AMI-57 harness drives the Go backend exactly as it drives the Python one.
//
//   - A text turn ("Begin.", "[feedback ready]", "Call next_line now.", "[silent 60s]") is
//     answered with a next_line tool call, then turn_complete.
//   - A tool response with a non-empty `say` is spoken in a new turn: an output_transcription
//     with the first words, then the audio (24 kHz PCM from a voice clip, in ChunkMS chunks at
//     Speed × real time) with the rest of the transcript spread across it, then
//     generation_complete and turn_complete. An empty `say` gets no audio.
//   - Mic audio goes through an energy VAD with VAD_SILENCE_MS. After speech and that much
//     silence it sends one input_transcription (AnswerWPS words per second of speech), then a
//     next_line call and turn_complete. Speech while the fake speaks interrupts it.
//   - The client side costs what google.golang.org/genai costs (codec.go): every send is
//     encoded and every message received is decoded as the SDK does. Not simulated: TLS to
//     Vertex, the websocket framing, Live's burst pacing and the network wait.
package fakelive

import (
	"context"
	"fmt"
	"io"
	"math"
	"math/rand"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"google.golang.org/genai"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// InBytesPerMS is 16 kHz mono 16-bit.
const InBytesPerMS = 32

// answerText is the input transcription's words (fake_live.py ANSWER_TEXT).
var answerText = strings.Fields("So one of the bigger challenges I faced recently was a migration of our billing service " +
	"to a new platform while customers were still using it every day. I started by mapping " +
	"every place the old service was called, and then I wrote a short plan with the team so " +
	"that everyone knew which part they owned. We moved the read traffic first, behind a flag, " +
	"and compared the results for two weeks before we switched any writes. There was one " +
	"disagreement about the timeline with another team, and I set up a call where each side " +
	"explained its constraints, which helped us agree on a staged cut over. In the end we " +
	"finished a week late but without any outage, and I learned to raise risks earlier and to " +
	"write them down where the whole team can see them.")

// Config is fake_live.py's FakeConfig; each field can be overridden with LOAD_<NAME>.
type Config struct {
	ChunkMS          int
	Speed            float64
	TextToToolS      float64
	EOSToToolS       float64
	ResponseToAudioS float64
	LineWPS          float64
	MinLineS         float64
	TranscriptEveryS float64
	AnswerWPS        float64
	VADRMS           float64
	VADStartMS       int
	VADSilenceMS     int
	ConnectS         float64
}

// DefaultConfig holds the values measured from 333 recorded production turns.
func DefaultConfig() Config {
	return Config{
		ChunkMS: 160, Speed: 1.07, TextToToolS: 0.4, EOSToToolS: 0.2, ResponseToAudioS: 0.5,
		LineWPS: 3.0, MinLineS: 5.0, TranscriptEveryS: 1.0, AnswerWPS: 2.6, VADRMS: 0.01,
		VADStartMS: 60, VADSilenceMS: 2000, ConnectS: 0.3,
	}
}

// ConfigFromEnv applies LOAD_* overrides; vadSilenceMS is the bridge's VAD_SILENCE_MS. A value
// that doesn't parse leaves the default, as FakeConfig.from_env's cast would fail loudly only
// in Python; the start-up line shows the values in effect.
func ConfigFromEnv(vadSilenceMS int) Config {
	cfg := DefaultConfig()
	if vadSilenceMS > 0 {
		cfg.VADSilenceMS = vadSilenceMS
	}
	ints := map[string]*int{
		"LOAD_CHUNK_MS": &cfg.ChunkMS, "LOAD_VAD_START_MS": &cfg.VADStartMS, "LOAD_VAD_SILENCE_MS": &cfg.VADSilenceMS,
	}
	floats := map[string]*float64{
		"LOAD_SPEED": &cfg.Speed, "LOAD_TEXT_TO_TOOL_S": &cfg.TextToToolS, "LOAD_EOS_TO_TOOL_S": &cfg.EOSToToolS,
		"LOAD_RESPONSE_TO_AUDIO_S": &cfg.ResponseToAudioS, "LOAD_LINE_WPS": &cfg.LineWPS,
		"LOAD_MIN_LINE_S": &cfg.MinLineS, "LOAD_TRANSCRIPT_EVERY_S": &cfg.TranscriptEveryS,
		"LOAD_ANSWER_WPS": &cfg.AnswerWPS, "LOAD_VAD_RMS": &cfg.VADRMS, "LOAD_CONNECT_S": &cfg.ConnectS,
	}
	for k, dst := range ints {
		if n, err := strconv.Atoi(os.Getenv(k)); err == nil {
			*dst = n
		}
	}
	for k, dst := range floats {
		if x, err := strconv.ParseFloat(os.Getenv(k), 64); err == nil {
			*dst = x
		}
	}
	return cfg
}

func (c Config) String() string {
	return fmt.Sprintf("FakeConfig(chunk_ms=%d, speed=%g, text_to_tool_s=%g, eos_to_tool_s=%g, "+
		"response_to_audio_s=%g, line_wps=%g, min_line_s=%g, transcript_every_s=%g, answer_wps=%g, "+
		"vad_rms=%g, vad_start_ms=%d, vad_silence_ms=%d, connect_s=%g)", c.ChunkMS, c.Speed, c.TextToToolS,
		c.EOSToToolS, c.ResponseToAudioS, c.LineWPS, c.MinLineS, c.TranscriptEveryS, c.AnswerWPS, c.VADRMS,
		c.VADStartMS, c.VADSilenceMS, c.ConnectS)
}

var (
	ids         atomic.Int64
	openSession atomic.Int64
)

// OpenSessions is the number of fake Live sessions open now (the probe's `sessions`).
func OpenSessions() int { return int(openSession.Load()) }

// Stats are the fake's per-session counters, logged on close.
type Stats struct {
	UpMsgs, UpBytes, DownMsgs, Lines, Utterances int
}

// Session is one fake Live connection.
type Session struct {
	cfg   Config
	voice *Voice
	n     int64
	log   *logx.Logger

	mu       sync.Mutex
	cond     *sync.Cond
	down     [][]byte
	closed   bool
	ctx      context.Context
	cancel   context.CancelFunc
	rng      *rand.Rand
	calls    int
	voicePos int
	speaking *speech
	stats    Stats

	// VAD state, in ms of mic audio
	runMS     float64
	inSpeech  bool
	uttMS     float64
	silenceMS float64
}

type speech struct {
	ctx    context.Context
	cancel context.CancelFunc
	done   chan struct{}
}

func (sp *speech) running() bool {
	select {
	case <-sp.done:
		return false
	default:
		return true
	}
}

// NewConnector returns the live.Connector that opens fake sessions.
func NewConnector(cfg Config, voice *Voice, model string) live.Connector {
	return func(ctx context.Context, setup *genai.LiveConnectConfig) (live.Session, error) {
		if _, err := encodeSetup(model, setup); err != nil { // what the SDK sends
			return nil, err
		}
		select {
		case <-time.After(time.Duration(cfg.ConnectS * float64(time.Second))):
		case <-ctx.Done():
			return nil, ctx.Err()
		}
		s := newSession(cfg, voice, logx.FromContext(ctx, "fake"))
		open := openSession.Add(1)
		s.log.Infof("fake live %d connected (open=%d, chunk=%dms x%.2f, voice=%s)", s.n, open,
			cfg.ChunkMS, cfg.Speed, voice.Source)
		return s, nil
	}
}

func newSession(cfg Config, voice *Voice, log *logx.Logger) *Session {
	ctx, cancel := context.WithCancel(context.Background())
	s := &Session{
		cfg: cfg, voice: voice, n: ids.Add(1), log: log, ctx: ctx, cancel: cancel,
		rng: rand.New(rand.NewSource(time.Now().UnixNano())),
	}
	s.cond = sync.NewCond(&s.mu)
	s.voicePos = s.rng.Intn(len(voice.Messages))
	return s
}

// ---- the client side, as the SDK does it ---------------------------------------------------

func (s *Session) wireSend(payload []byte) {
	s.mu.Lock()
	s.stats.UpMsgs++
	s.stats.UpBytes += len(payload)
	s.mu.Unlock()
}

// SendAudio sends realtimeInput.audio; the decoded audio goes to the fake's VAD.
func (s *Session) SendAudio(pcm []byte) error {
	b, err := encodeRealtimeInput(genai.LiveRealtimeInput{Audio: &genai.Blob{Data: pcm, MIMEType: live.InMIME}})
	if err != nil {
		return err
	}
	s.wireSend(b)
	s.onMic(pcm)
	return nil
}

// SendAudioStreamEnd sends realtimeInput.audioStreamEnd: the utterance ends now.
func (s *Session) SendAudioStreamEnd() error {
	b, err := encodeRealtimeInput(genai.LiveRealtimeInput{AudioStreamEnd: true})
	if err != nil {
		return err
	}
	s.wireSend(b)
	s.mu.Lock()
	s.endUtterance("audio_stream_end")
	s.mu.Unlock()
	return nil
}

// SendText sends clientContent with turnComplete; Live answers with a tool call.
func (s *Session) SendText(text string) error {
	b, err := encodeClientMessage(&genai.LiveClientMessage{ClientContent: &genai.LiveClientContent{
		Turns: []*genai.Content{{Role: "user", Parts: []*genai.Part{{Text: text}}}}, TurnComplete: true,
	}})
	if err != nil {
		return err
	}
	s.wireSend(b)
	go s.toolCallAfter(s.cfg.TextToToolS)
	return nil
}

// SendToolResponse answers next_line: a non-empty `say` is spoken after the line being spoken (WHEN_IDLE).
func (s *Session) SendToolResponse(resp *genai.FunctionResponse) error {
	b, err := encodeClientMessage(&genai.LiveClientMessage{ToolResponse: &genai.LiveClientToolResponse{
		FunctionResponses: []*genai.FunctionResponse{resp},
	}})
	if err != nil {
		return err
	}
	s.wireSend(b)
	say, _ := resp.Response["say"].(string)
	if say == "" {
		return nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return nil
	}
	prev := s.speaking
	ctx, cancel := context.WithCancel(s.ctx)
	sp := &speech{ctx: ctx, cancel: cancel, done: make(chan struct{})}
	s.speaking = sp
	go func() {
		defer close(sp.done)
		s.speak(sp, say, prev)
	}()
	return nil
}

// Receive returns the next message, decoded as the SDK does; io.EOF once closed.
func (s *Session) Receive() (*genai.LiveServerMessage, error) {
	s.mu.Lock()
	for len(s.down) == 0 && !s.closed {
		s.cond.Wait()
	}
	if len(s.down) == 0 {
		s.mu.Unlock()
		return nil, io.EOF
	}
	raw := s.down[0]
	s.down[0] = nil
	s.down = s.down[1:]
	s.mu.Unlock()
	return decodeServerMessage(raw)
}

// Close ends the session: every pending task stops, Receive returns io.EOF.
func (s *Session) Close() error {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return nil
	}
	s.closed = true
	s.down = nil
	st := s.stats
	s.cond.Broadcast()
	s.mu.Unlock()
	s.cancel()
	open := openSession.Add(-1)
	s.log.Infof("fake live %d closed {'up_msgs': %d, 'up_bytes': %d, 'down_msgs': %d, 'lines': %d, "+
		"'utterances': %d} (open=%d)", s.n, st.UpMsgs, st.UpBytes, st.DownMsgs, st.Lines, st.Utterances, open)
	return nil
}

// ---- Live's side ------------------------------------------------------------------------------

// emitLocked queues a message (s.mu held); a speech that was cancelled emits nothing more.
func (s *Session) emitLocked(sp *speech, msg []byte) {
	if s.closed || (sp != nil && sp.ctx.Err() != nil) {
		return
	}
	s.stats.DownMsgs++
	s.down = append(s.down, msg)
	s.cond.Signal()
}

func (s *Session) sleep(ctx context.Context, d time.Duration) bool {
	if d <= 0 {
		return ctx.Err() == nil
	}
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-t.C:
		return true
	case <-ctx.Done():
		return false
	}
}

func (s *Session) emitToolCallLocked() {
	s.calls++
	id := fmt.Sprintf("load%d_%d", s.n, s.calls)
	s.emitLocked(nil, []byte(`{"toolCall": {"functionCalls": [{"id": "`+id+`", "name": "next_line", "args": {}}]}}`))
	s.emitLocked(nil, []byte(`{"serverContent": {"turnComplete": true}}`))
	s.emitLocked(nil, []byte(fmt.Sprintf(`{"sessionResumptionUpdate": {"newHandle": "load-%d", "resumable": true}}`, s.n)))
}

func (s *Session) toolCallAfter(delay float64) {
	if !s.sleep(s.ctx, time.Duration(delay*float64(time.Second))) {
		return
	}
	s.mu.Lock()
	s.emitToolCallLocked()
	s.mu.Unlock()
}

func jsonText(t string) string {
	b, _ := marshalString(t)
	return b
}

func (s *Session) speak(sp *speech, say string, prev *speech) {
	if prev != nil {
		select { // WHEN_IDLE: the new line follows the one being spoken
		case <-prev.done:
		case <-sp.ctx.Done():
			return
		}
	}
	cfg := s.cfg
	if !s.sleep(sp.ctx, time.Duration(cfg.ResponseToAudioS*float64(time.Second))) {
		return
	}
	words := strings.Fields(say)
	seconds := float64(len(words)) / cfg.LineWPS
	if len(words) >= 4 {
		seconds = math.Max(seconds, cfg.MinLineS)
	}
	n := max(1, int(math.RoundToEven(seconds*1000/float64(cfg.ChunkMS))))
	k := max(1, min(len(words), int(math.RoundToEven(seconds/cfg.TranscriptEveryS))))
	first := min(3, len(words))
	rest := words[first:]
	parts := max(1, k-1)
	groups := [][]string{words[:first]}
	for i := 0; i < parts; i++ {
		groups = append(groups, rest[i*len(rest)/parts:(i+1)*len(rest)/parts])
	}
	due := make([]int, len(groups))
	for i := 1; i < len(groups); i++ {
		due[i] = i * n / len(groups)
	}
	s.mu.Lock()
	s.stats.Lines++
	s.mu.Unlock()
	g := 0
	t0 := time.Now()
	step := time.Duration(float64(cfg.ChunkMS) / cfg.Speed * float64(time.Millisecond))
	for i := 0; i < n; i++ {
		s.mu.Lock()
		for g < len(groups) && due[g] <= i {
			if len(groups[g]) > 0 {
				text := strings.Join(groups[g], " ")
				if g > 0 {
					text = " " + text
				}
				s.emitLocked(sp, []byte(`{"serverContent": {"outputTranscription": {"text": `+jsonText(text)+`}}}`))
			}
			g++
		}
		s.emitLocked(sp, s.voice.Messages[s.voicePos])
		s.voicePos = (s.voicePos + 1) % len(s.voice.Messages)
		s.mu.Unlock()
		if !s.sleep(sp.ctx, time.Until(t0.Add(time.Duration(i+1)*step))) {
			return
		}
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	for ; g < len(groups); g++ {
		if len(groups[g]) > 0 {
			s.emitLocked(sp, []byte(`{"serverContent": {"outputTranscription": {"text": `+
				jsonText(" "+strings.Join(groups[g], " "))+`}}}`))
		}
	}
	s.emitLocked(sp, []byte(`{"serverContent": {"generationComplete": true}}`))
	s.emitLocked(sp, []byte(`{"serverContent": {"turnComplete": true}}`))
}

// rms samples every 4th sample, as fake_live.py's _rms.
func rms(pcm []byte) float64 {
	n := len(pcm) / 2
	if n == 0 {
		return 0
	}
	var sum float64
	cnt := 0
	for i := 0; i < n; i += 4 {
		v := float64(int16(uint16(pcm[2*i]) | uint16(pcm[2*i+1])<<8))
		sum += v * v
		cnt++
	}
	return math.Sqrt(sum/float64(cnt)) / 32768.0
}

func (s *Session) onMic(pcm []byte) {
	ms := float64(len(pcm)) / InBytesPerMS
	speechNow := rms(pcm) >= s.cfg.VADRMS
	s.mu.Lock()
	defer s.mu.Unlock()
	if !s.inSpeech {
		if speechNow {
			s.runMS += ms
		} else {
			s.runMS = 0
		}
		if s.runMS >= float64(s.cfg.VADStartMS) {
			s.inSpeech = true
			s.uttMS, s.silenceMS = s.runMS, 0
			if sp := s.speaking; sp != nil && sp.running() {
				sp.cancel()
				s.emitLocked(nil, []byte(`{"serverContent": {"interrupted": true}}`))
				s.log.Infof("fake live %d: speech while speaking → interrupted", s.n)
			}
		}
		return
	}
	if speechNow {
		s.uttMS += s.silenceMS + ms
		s.silenceMS = 0
		return
	}
	s.silenceMS += ms
	if s.silenceMS >= float64(s.cfg.VADSilenceMS) {
		s.endUtterance("silence")
	}
}

// endUtterance (s.mu held).
func (s *Session) endUtterance(why string) {
	if !s.inSpeech {
		return
	}
	s.inSpeech = false
	s.runMS = 0
	seconds := s.uttMS / 1000
	n := max(3, int(math.RoundToEven(seconds*s.cfg.AnswerWPS)))
	start := s.rng.Intn(len(answerText))
	words := make([]string, n)
	for i := range words {
		words[i] = answerText[(start+i)%len(answerText)]
	}
	s.stats.Utterances++
	s.log.Infof("fake live %d: end of speech (%s) after %.1fs → transcript of %d words", s.n, why, seconds, n)
	text := strings.Join(words, " ")
	text = strings.ToUpper(text[:1]) + text[1:] + "."
	s.emitLocked(nil, []byte(`{"serverContent": {"inputTranscription": {"text": `+jsonText(text)+`}}}`))
	go s.toolCallAfter(s.cfg.EOSToToolS)
}
