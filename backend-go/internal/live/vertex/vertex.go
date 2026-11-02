// Package vertex is the real Gemini Live client on google.golang.org/genai (Vertex AI backend),
// with the setup of backend/app/live/session.py build_config (live.BuildConfig).
//
// Agents never connect it (CLAUDE.md rule 8): its tests run against a local fake websocket
// server (Options.BaseURL), and the server refuses LIVE_MODE=vertex unless the owner sets
// ALLOW_REAL_MODEL_CALLS=1. README.md has the owner's one-real-test command.
package vertex

import (
	"context"
	"errors"
	"net/http"
	"sync"

	"cloud.google.com/go/auth"
	"google.golang.org/genai"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// Options select the project, region and model. BaseURL, Credentials and HTTPClient exist for
// tests (a fake transport); production leaves them empty and uses Application Default
// Credentials against <location>-aiplatform.googleapis.com.
type Options struct {
	Project     string
	Location    string
	Model       string
	BaseURL     string
	Credentials *auth.Credentials
	HTTPClient  *http.Client
}

// NewConnector returns a live.Connector; the genai client is built on the first connect.
func NewConnector(opts Options) (live.Connector, error) {
	if opts.Project == "" {
		return nil, errors.New("vertex live: GOOGLE_CLOUD_PROJECT is required")
	}
	if opts.Location == "" {
		opts.Location = "us-central1"
	}
	var (
		once      sync.Once
		client    *genai.Client
		clientErr error
	)
	return func(ctx context.Context, cfg *genai.LiveConnectConfig) (live.Session, error) {
		once.Do(func() {
			cc := &genai.ClientConfig{
				Backend:     genai.BackendVertexAI,
				Project:     opts.Project,
				Location:    opts.Location,
				Credentials: opts.Credentials,
				HTTPClient:  opts.HTTPClient,
			}
			if opts.BaseURL != "" {
				cc.HTTPOptions = genai.HTTPOptions{BaseURL: opts.BaseURL}
			}
			client, clientErr = genai.NewClient(ctx, cc)
		})
		if clientErr != nil {
			return nil, clientErr
		}
		log := logx.FromContext(ctx, "live")
		log.Infof("connecting model=%s project=%s", opts.Model, opts.Project)
		s, err := client.Live.Connect(ctx, opts.Model, cfg)
		if err != nil {
			return nil, err
		}
		log.Infof("connected")
		return &session{s: s}, nil
	}, nil
}

// session adapts genai.Session to live.Session.
type session struct{ s *genai.Session }

func (v *session) SendAudio(pcm []byte) error {
	return v.s.SendRealtimeInput(genai.LiveRealtimeInput{Audio: &genai.Blob{Data: pcm, MIMEType: live.InMIME}})
}

func (v *session) SendAudioStreamEnd() error {
	return v.s.SendRealtimeInput(genai.LiveRealtimeInput{AudioStreamEnd: true})
}

func (v *session) SendText(text string) error {
	return v.s.SendClientContent(genai.LiveClientContentInput{
		Turns:        []*genai.Content{{Role: "user", Parts: []*genai.Part{{Text: text}}}},
		TurnComplete: genai.Ptr(true),
	})
}

func (v *session) SendToolResponse(resp *genai.FunctionResponse) error {
	return v.s.SendToolResponse(genai.LiveToolResponseInput{FunctionResponses: []*genai.FunctionResponse{resp}})
}

func (v *session) Receive() (*genai.LiveServerMessage, error) { return v.s.Receive() }

func (v *session) Close() error { return v.s.Close() }
