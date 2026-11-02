package fakelive

import (
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"math"
	"strings"
	"testing"
	"time"

	"google.golang.org/genai"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

func fastConfig() Config {
	c := DefaultConfig()
	c.Speed, c.TextToToolS, c.EOSToToolS, c.ResponseToAudioS, c.ConnectS = 50, 0.01, 0.01, 0.01, 0
	c.MinLineS, c.VADSilenceMS = 1, 200
	return c
}

func open(t *testing.T, cfg Config) *Session {
	t.Helper()
	voice, err := NewVoice("", cfg.ChunkMS)
	if err != nil {
		t.Fatal(err)
	}
	conn := NewConnector(cfg, voice, "gemini-test")
	s, err := conn(context.Background(), live.BuildConfig(testSettings(), "", ""))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = s.Close() })
	return s.(*Session)
}

func recv(t *testing.T, s *Session) *genai.LiveServerMessage {
	t.Helper()
	ch := make(chan *genai.LiveServerMessage, 1)
	go func() { m, _ := s.Receive(); ch <- m }()
	select {
	case m := <-ch:
		return m
	case <-time.After(3 * time.Second):
		t.Fatal("no message")
		return nil
	}
}

func tone(ms int, amp float64) []byte {
	n := 16 * ms
	b := make([]byte, 2*n)
	for i := 0; i < n; i++ {
		v := int16(amp * 32767 * math.Sin(2*math.Pi*220*float64(i)/16000))
		binary.LittleEndian.PutUint16(b[2*i:], uint16(v))
	}
	return b
}

func TestCodecRoundTripsAsTheSDK(t *testing.T) {
	pcm := []byte{1, 2, 3, 4}
	b, err := encodeRealtimeInput(genai.LiveRealtimeInput{Audio: &genai.Blob{Data: pcm, MIMEType: live.InMIME}})
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]map[string]map[string]string
	if err := json.Unmarshal(b, &m); err != nil {
		t.Fatal(err)
	}
	if m["realtimeInput"]["audio"]["data"] != base64.StdEncoding.EncodeToString(pcm) ||
		m["realtimeInput"]["audio"]["mimeType"] != "audio/pcm;rate=16000" {
		t.Fatalf("wire %s", b)
	}
	msg, err := decodeServerMessage([]byte(`{"serverContent":{"modelTurn":{"parts":[{"inlineData":{"mimeType":"audio/pcm;rate=24000","data":"AQID"}}]},"turnComplete":true}}`))
	if err != nil || string(msg.ServerContent.ModelTurn.Parts[0].InlineData.Data) != "\x01\x02\x03" || !msg.ServerContent.TurnComplete {
		t.Fatalf("decoded %+v %v", msg, err)
	}
	if _, err := decodeServerMessage([]byte(`{"error":{"code":1}}`)); err == nil {
		t.Fatal("an error message is an error")
	}
}

func TestTextTurnIsAnsweredWithAToolCall(t *testing.T) {
	s := open(t, fastConfig())
	if err := s.SendText(live.BeginText); err != nil {
		t.Fatal(err)
	}
	m := recv(t, s)
	if m.ToolCall == nil || m.ToolCall.FunctionCalls[0].Name != "next_line" ||
		!strings.HasPrefix(m.ToolCall.FunctionCalls[0].ID, "load") {
		t.Fatalf("first message %+v", m)
	}
	if m := recv(t, s); !m.ServerContent.TurnComplete {
		t.Fatal("turn_complete follows the call")
	}
	if m := recv(t, s); m.SessionResumptionUpdate == nil || !m.SessionResumptionUpdate.Resumable {
		t.Fatal("a resumption handle follows")
	}
}

func TestToolResponseIsSpokenWithTranscriptThenComplete(t *testing.T) {
	s := open(t, fastConfig())
	say := "Tell me about a time you disagreed with a colleague."
	if err := s.SendToolResponse(live.NextLineResponse("c1", say, false, false)); err != nil {
		t.Fatal(err)
	}
	var heard strings.Builder
	audio, gen := 0, false
	for {
		m := recv(t, s)
		sc := m.ServerContent
		if sc.OutputTranscription != nil {
			if audio == 0 && heard.Len() > 0 {
				t.Fatal("only the first words come before the first audio")
			}
			heard.WriteString(sc.OutputTranscription.Text)
		}
		if sc.ModelTurn != nil {
			if heard.Len() == 0 {
				t.Fatal("the transcript's first words come before the audio")
			}
			audio += len(sc.ModelTurn.Parts[0].InlineData.Data)
		}
		gen = gen || sc.GenerationComplete
		if sc.TurnComplete {
			break
		}
	}
	if heard.String() != say || !gen {
		t.Fatalf("heard %q gen=%v", heard.String(), gen)
	}
	// 10 words at 3 words/s = 3.33 s, in 160 ms chunks.
	if chunks := audio / (160 * OutBytesPerMS); chunks != 21 {
		t.Fatalf("chunks %d", chunks)
	}
	if err := s.SendToolResponse(live.NextLineResponse("c2", "", false, false)); err != nil {
		t.Fatal(err)
	}
}

func TestEndOfSpeechGivesTranscriptThenToolCall(t *testing.T) {
	cfg := fastConfig()
	s := open(t, cfg)
	for i := 0; i < 25; i++ { // 0.5 s of speech
		_ = s.SendAudio(tone(20, 0.3))
	}
	for i := 0; i < 11; i++ { // 220 ms of silence ≥ VAD_SILENCE_MS
		_ = s.SendAudio(make([]byte, 640))
	}
	m := recv(t, s)
	it := m.ServerContent.InputTranscription
	if it == nil || len(strings.Fields(it.Text)) != 3 || !strings.HasSuffix(it.Text, ".") {
		t.Fatalf("transcript %+v", m.ServerContent)
	}
	if m := recv(t, s); m.ToolCall == nil {
		t.Fatal("a tool call follows the transcript")
	}
	if s.stats.Utterances != 1 || s.stats.UpMsgs != 36 {
		t.Fatalf("stats %+v", s.stats)
	}
}

func TestSpeechWhileSpeakingInterrupts(t *testing.T) {
	cfg := fastConfig()
	cfg.Speed = 1
	s := open(t, cfg)
	_ = s.SendToolResponse(live.NextLineResponse("c1", "One two three four five six seven.", false, false))
	for {
		if m := recv(t, s); m.ServerContent != nil && m.ServerContent.ModelTurn != nil {
			break
		}
	}
	for i := 0; i < 4; i++ {
		_ = s.SendAudio(tone(20, 0.3))
	}
	for {
		m := recv(t, s)
		if m.ServerContent != nil && m.ServerContent.Interrupted {
			break
		}
		if m.ServerContent != nil && m.ServerContent.TurnComplete {
			t.Fatal("the line was not interrupted")
		}
	}
}

func TestCloseEndsReceive(t *testing.T) {
	s := open(t, fastConfig())
	before := OpenSessions()
	_ = s.Close()
	if _, err := s.Receive(); !errors.Is(err, io.EOF) || OpenSessions() != before-1 {
		t.Fatalf("receive after close: %v, open %d→%d", err, before, OpenSessions())
	}
}

func TestConfigFromEnv(t *testing.T) {
	t.Setenv("LOAD_CHUNK_MS", "40")
	t.Setenv("LOAD_SPEED", "1.5")
	c := ConfigFromEnv(1500)
	if c.ChunkMS != 40 || c.Speed != 1.5 || c.VADSilenceMS != 1500 || c.LineWPS != 3 {
		t.Fatalf("config %+v", c)
	}
}

func TestVoiceFromWAVIsResampledTo24k(t *testing.T) {
	dir := t.TempDir()
	path := dir + "/v.wav"
	pcm := tone(1000, 0.5)
	writeWAV(t, path, pcm, 16000)
	v, err := NewVoice(path, 160)
	if err != nil {
		t.Fatal(err)
	}
	if len(v.Messages) != 6 || v.Seconds != 0.96 { // 1 s at 24 kHz → six 160 ms chunks
		t.Fatalf("messages %d seconds %v", len(v.Messages), v.Seconds)
	}
}

func writeWAV(t *testing.T, path string, pcm []byte, rate int) {
	t.Helper()
	h := make([]byte, 44)
	copy(h[0:], "RIFF")
	binary.LittleEndian.PutUint32(h[4:], uint32(36+len(pcm)))
	copy(h[8:], "WAVEfmt ")
	binary.LittleEndian.PutUint32(h[16:], 16)
	binary.LittleEndian.PutUint16(h[20:], 1)
	binary.LittleEndian.PutUint16(h[22:], 1)
	binary.LittleEndian.PutUint32(h[24:], uint32(rate))
	binary.LittleEndian.PutUint32(h[28:], uint32(rate*2))
	binary.LittleEndian.PutUint16(h[32:], 2)
	binary.LittleEndian.PutUint16(h[34:], 16)
	copy(h[36:], "data")
	binary.LittleEndian.PutUint32(h[40:], uint32(len(pcm)))
	if err := writeFile(path, append(h, pcm...)); err != nil {
		t.Fatal(err)
	}
}

func init() { logx.Setup(logx.Warn, nil) }

func TestAudioStreamEndEndsTheUtteranceNow(t *testing.T) {
	s := open(t, fastConfig())
	for i := 0; i < 10; i++ {
		_ = s.SendAudio(tone(20, 0.3))
	}
	if err := s.SendAudioStreamEnd(); err != nil {
		t.Fatal(err)
	}
	if m := recv(t, s); m.ServerContent == nil || m.ServerContent.InputTranscription == nil {
		t.Fatalf("no transcript after audio_stream_end: %+v", m)
	}
	if !strings.Contains(fastConfig().String(), "chunk_ms=160") {
		t.Fatal("config string")
	}
}

func BenchmarkSendAudioCodec(b *testing.B) {
	pcm := tone(20, 0.3)
	b.ReportAllocs()
	for b.Loop() {
		if _, err := encodeRealtimeInput(genai.LiveRealtimeInput{Audio: &genai.Blob{Data: pcm, MIMEType: live.InMIME}}); err != nil {
			b.Fatal(err)
		}
	}
}

func BenchmarkReceiveAudioCodec(b *testing.B) {
	v, err := NewVoice("", 160)
	if err != nil {
		b.Fatal(err)
	}
	b.ReportAllocs()
	for b.Loop() {
		if _, err := decodeServerMessage(v.Messages[0]); err != nil {
			b.Fatal(err)
		}
	}
}

func FuzzDecodeServerMessage(f *testing.F) {
	f.Add([]byte(`{"serverContent":{"turnComplete":true}}`))
	f.Add([]byte(`{"toolCall":{"functionCalls":[{"id":"c1","name":"next_line"}]}}`))
	f.Add([]byte(`{"error":{}}`))
	f.Fuzz(func(_ *testing.T, raw []byte) {
		_, _ = decodeServerMessage(raw) // must not panic on anything the wire brings
	})
}
