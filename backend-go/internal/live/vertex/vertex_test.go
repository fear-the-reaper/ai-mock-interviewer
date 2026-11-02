package vertex

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"cloud.google.com/go/auth"
	"github.com/gorilla/websocket"
	"google.golang.org/genai"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
)

// The fake transport: a local websocket server on 127.0.0.1 speaking Live's wire format. No
// request leaves the machine (CLAUDE.md rule 8); the token and project are obviously fake.

type staticToken struct{}

func (staticToken) Token(context.Context) (*auth.Token, error) {
	return &auth.Token{Value: "fake-token", Type: "Bearer"}, nil
}

// loopbackOnly refuses every HTTP request that is not to 127.0.0.1.
type loopbackOnly struct{}

func (loopbackOnly) RoundTrip(r *http.Request) (*http.Response, error) {
	if h, _, _ := net.SplitHostPort(r.URL.Host); h != "127.0.0.1" {
		return nil, errors.New("test: refused non-loopback request to " + r.URL.Host)
	}
	return http.DefaultTransport.RoundTrip(r)
}

type fakeLive struct {
	srv    *httptest.Server
	header chan http.Header
	path   chan string
	recv   chan map[string]any
	send   chan string
}

func newFakeLive(t *testing.T) *fakeLive {
	t.Helper()
	f := &fakeLive{header: make(chan http.Header, 1), path: make(chan string, 1),
		recv: make(chan map[string]any, 64), send: make(chan string, 64)}
	up := websocket.Upgrader{}
	f.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		f.header <- r.Header.Clone()
		f.path <- r.URL.Path
		c, err := up.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer func() { _ = c.Close() }() // test server teardown
		// Live answers the setup message with setupComplete; the SDK waits for it.
		if _, b, err := c.ReadMessage(); err == nil {
			var m map[string]any
			if json.Unmarshal(b, &m) == nil {
				f.recv <- m
			}
			if c.WriteMessage(websocket.TextMessage, []byte(`{"setupComplete":{}}`)) != nil {
				return
			}
		}
		go func() {
			for msg := range f.send {
				if c.WriteMessage(websocket.TextMessage, []byte(msg)) != nil {
					return
				}
			}
		}()
		for {
			_, b, err := c.ReadMessage()
			if err != nil {
				return
			}
			var m map[string]any
			if json.Unmarshal(b, &m) == nil {
				f.recv <- m
			}
		}
	}))
	t.Cleanup(func() { close(f.send); f.srv.Close() })
	return f
}

func (f *fakeLive) next(t *testing.T) map[string]any {
	t.Helper()
	select {
	case m := <-f.recv:
		return m
	case <-time.After(3 * time.Second):
		t.Fatal("the fake Live server got nothing")
		return nil
	}
}

func connector(t *testing.T, f *fakeLive) live.Connector {
	t.Helper()
	for _, k := range []string{"GOOGLE_API_KEY", "GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI",
		"GOOGLE_VERTEX_BASE_URL", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION"} {
		t.Setenv(k, "")
	}
	conn, err := NewConnector(Options{
		Project: "fake-proj", Location: "us-central1", Model: "gemini-test-live",
		BaseURL:     "ws://" + f.srv.Listener.Addr().String() + "/",
		Credentials: auth.NewCredentials(&auth.CredentialsOptions{TokenProvider: staticToken{}}),
		HTTPClient:  &http.Client{Transport: loopbackOnly{}},
	})
	if err != nil {
		t.Fatal(err)
	}
	return conn
}

func settings() config.Settings {
	s := config.Load()
	s.VADSilenceMS, s.VoicePrompt, s.NextLineBlocking = 2000, "v3", false
	return s
}

func dig(m map[string]any, path ...string) any {
	var cur any = m
	for _, p := range path {
		mm, ok := cur.(map[string]any)
		if !ok {
			return nil
		}
		cur = mm[p]
	}
	return cur
}

func TestSetupIsBuildConfigOnTheVertexWire(t *testing.T) {
	f := newFakeLive(t)
	s, err := connector(t, f)(context.Background(), live.BuildConfig(settings(), "", ""))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = s.Close() }() // the fake server goes with the test
	if h := <-f.header; h.Get("Authorization") != "Bearer fake-token" {
		t.Fatalf("auth header %q", h.Get("Authorization"))
	}
	if p := <-f.path; p != "/ws/google.cloud.aiplatform.v1beta1.LlmBidiService/BidiGenerateContent" {
		t.Fatalf("path %s", p)
	}
	setup := f.next(t)["setup"].(map[string]any)
	checks := map[string]any{
		"model": "projects/fake-proj/locations/us-central1/publishers/google/models/gemini-test-live",
	}
	for k, want := range checks {
		if setup[k] != want {
			t.Errorf("setup.%s = %v, want %v", k, setup[k], want)
		}
	}
	if m := dig(setup, "generationConfig", "responseModalities"); m == nil || m.([]any)[0] != "AUDIO" {
		t.Errorf("responseModalities %v", m)
	}
	for _, k := range []string{"inputAudioTranscription", "outputAudioTranscription", "sessionResumption"} {
		if _, ok := setup[k].(map[string]any); !ok {
			t.Errorf("%s missing: %v", k, setup[k])
		}
	}
	if dig(setup, "contextWindowCompression", "slidingWindow") == nil {
		t.Error("contextWindowCompression.slidingWindow missing")
	}
	aad := dig(setup, "realtimeInputConfig", "automaticActivityDetection").(map[string]any)
	if aad["endOfSpeechSensitivity"] != "END_SENSITIVITY_LOW" || aad["silenceDurationMs"] != 2000.0 ||
		aad["prefixPaddingMs"] != 300.0 {
		t.Errorf("activity detection %v", aad)
	}
	decl := setup["tools"].([]any)[0].(map[string]any)["functionDeclarations"].([]any)[0].(map[string]any)
	if decl["name"] != "next_line" || decl["behavior"] != "NON_BLOCKING" ||
		decl["description"] != "Get the exact line to say next. Call before every reply." {
		t.Errorf("next_line declaration %v", decl)
	}
	text := dig(setup, "systemInstruction", "parts").([]any)[0].(map[string]any)["text"].(string)
	if !strings.HasPrefix(text, "# Who you are\n"+live.DefaultPersona) || !strings.Contains(text, "call next_line") {
		t.Errorf("system instruction %q", text)
	}
}

func TestSendsAudioTextAndToolResponseAndReceives(t *testing.T) {
	f := newFakeLive(t)
	s, err := connector(t, f)(context.Background(), live.BuildConfig(settings(), "", ""))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = s.Close() }() // the fake server goes with the test
	f.next(t)                        // setup
	pcm := []byte{1, 0, 2, 0}
	if err := s.SendAudio(pcm); err != nil {
		t.Fatal(err)
	}
	audio := dig(f.next(t), "realtimeInput", "audio").(map[string]any)
	if audio["mimeType"] != "audio/pcm;rate=16000" || audio["data"] != base64.StdEncoding.EncodeToString(pcm) {
		t.Fatalf("audio %v", audio)
	}
	_ = s.SendAudioStreamEnd()
	if dig(f.next(t), "realtimeInput", "audioStreamEnd") != true {
		t.Fatal("audioStreamEnd")
	}
	_ = s.SendText(live.BeginText)
	cc := f.next(t)["clientContent"].(map[string]any)
	turn := cc["turns"].([]any)[0].(map[string]any)
	if cc["turnComplete"] != true || turn["role"] != "user" || turn["parts"].([]any)[0].(map[string]any)["text"] != "Begin." {
		t.Fatalf("client content %v", cc)
	}
	_ = s.SendToolResponse(live.NextLineResponse("c1", "Hello.", false, false))
	fr := dig(f.next(t), "toolResponse", "functionResponses").([]any)[0].(map[string]any)
	if fr["id"] != "c1" || fr["name"] != "next_line" || fr["scheduling"] != "WHEN_IDLE" ||
		dig(fr, "response", "say") != "Hello." || dig(fr, "response", "end") != false {
		t.Fatalf("tool response %v", fr)
	}

	f.send <- `{"toolCall":{"functionCalls":[{"id":"c2","name":"next_line","args":{}}]}}`
	f.send <- `{"serverContent":{"outputTranscription":{"text":"Hello."},"modelTurn":{"parts":[{"inlineData":{"mimeType":"audio/pcm;rate=24000","data":"AQIDBA=="}}]}}}`
	f.send <- `{"serverContent":{"turnComplete":true}}`
	f.send <- `{"sessionResumptionUpdate":{"newHandle":"h-2","resumable":true}}`
	m, err := s.Receive() // the SDK hands back the setupComplete it waited for first
	if err != nil || m.SetupComplete == nil {
		t.Fatalf("first message %+v %v", m, err)
	}
	m, err = s.Receive()
	if err != nil || m.ToolCall == nil || m.ToolCall.FunctionCalls[0].ID != "c2" {
		t.Fatalf("tool call %+v %v", m, err)
	}
	m, _ = s.Receive()
	if m.ServerContent.OutputTranscription.Text != "Hello." || string(m.ServerContent.ModelTurn.Parts[0].InlineData.Data) != "\x01\x02\x03\x04" {
		t.Fatalf("content %+v", m.ServerContent)
	}
	if m, _ = s.Receive(); !m.ServerContent.TurnComplete {
		t.Fatal("turn complete")
	}
	if m, _ = s.Receive(); m.SessionResumptionUpdate.NewHandle != "h-2" {
		t.Fatal("resumption update")
	}
}

// The bridge runs unchanged on the Vertex client: a tool call reaches the loop's inbox.
func TestBridgeOnTheVertexClient(t *testing.T) {
	f := newFakeLive(t)
	clock, _ := call.NewClock(60, 120, nil)
	c := call.New("i1", "u1", nil, clock)
	b := live.NewBridge(c, settings(), connector(t, f))
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go b.Run(ctx)
	<-b.Connected()
	f.next(t) // setup
	if err := b.SendText(live.BeginText); err != nil {
		t.Fatal(err)
	}
	f.next(t)
	f.send <- `{"toolCall":{"functionCalls":[{"id":"c9","name":"next_line"}]}}`
	select {
	case ev := <-c.Inbox:
		if tc, ok := ev.(call.ToolCall); !ok || tc.ID != "c9" {
			t.Fatalf("event %#v", ev)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("no tool call")
	}
	b.Close()
}

func TestNoProjectIsRefused(t *testing.T) {
	if _, err := NewConnector(Options{}); err == nil {
		t.Fatal("a project is required")
	}
}

// Guard: genai's types the bridge reads keep their names (a compile-time check of the wire).
var _ = genai.LiveServerMessage{}.SessionResumptionUpdate
