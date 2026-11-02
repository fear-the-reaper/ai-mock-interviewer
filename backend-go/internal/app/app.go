// Package app wires the settings into a server: startup checks, the Live implementation, the
// dev room's content.
package app

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/interview"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live/fakelive"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/live/vertex"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/netconfig"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/server"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/samples"
)

// Options beyond the settings.
type Options struct {
	// Voice is the fake Live's interviewer clip (16 or 24 kHz mono 16-bit WAV); empty:
	// synthetic speech-shaped noise.
	Voice string
}

// Build checks the settings and makes the server.
func Build(set config.Settings, opts Options) (*server.Server, error) {
	log := logx.New("app")
	if set.Production() {
		var refused []string
		if set.DevRoom {
			refused = append(refused, "DEV_ROOM=1")
		}
		if set.LMFake {
			refused = append(refused, "LM_FAKE=1")
		}
		if set.LiveMode == "fake" {
			refused = append(refused, "LIVE_MODE=fake")
		}
		if len(refused) > 0 {
			return nil, fmt.Errorf("ENV=production refuses %v: the dev room has no auth and the fakes "+
				"are for tests", refused)
		}
	}
	ice, err := netconfig.ParseIceServers(set.IceServers, set.Production())
	if err != nil {
		return nil, err
	}
	connect, err := connector(set, opts)
	if err != nil {
		return nil, err
	}
	bank, bankPath, err := devBank(set)
	if err != nil {
		return nil, err
	}
	for _, line := range server.StartupLines(set, ice) {
		log.Infof("%s", line)
	}
	return server.New(set, ice, connect, bank, bankPath), nil
}

// connector picks the Live implementation (LIVE_MODE).
func connector(set config.Settings, opts Options) (live.Connector, error) {
	switch set.LiveMode {
	case "fake":
		cfg := fakelive.ConfigFromEnv(set.VADSilenceMS)
		voice, err := fakelive.NewVoice(opts.Voice, cfg.ChunkMS)
		if err != nil {
			return nil, err
		}
		logx.New("fake").Infof("fake Live %s, voice=%s (%.1fs)", cfg, voice.Source, voice.Seconds)
		return fakelive.NewConnector(cfg, voice, set.LiveModel), nil
	case "vertex":
		// Phase 1: the Vertex client runs only for the owner's explicit real test (rule 8).
		if !set.AllowRealModelCalls {
			return nil, errors.New("LIVE_MODE=vertex refused: real Gemini Live calls need the owner's " +
				"explicit ALLOW_REAL_MODEL_CALLS=1 (phase 1)")
		}
		return vertex.NewConnector(vertex.Options{
			Project: set.GoogleCloudProject, Location: set.GoogleCloudLocation, Model: set.LiveModel,
		})
	default:
		return nil, fmt.Errorf("LIVE_MODE=%q: use fake or vertex", set.LiveMode)
	}
}

// devBank is DEV_BANK, or the embedded general bank when DEV_BANK is the default path and no
// such file exists relative to the working directory.
func devBank(set config.Settings) (*interview.Bank, string, error) {
	path := set.DevBank
	if path == "" || (path == "samples/general-bank-v2.json" && !exists(path)) {
		b, err := interview.ParseBank(samples.GeneralBankV2, "embedded samples/general-bank-v2.json")
		return b, "embedded samples/general-bank-v2.json", err
	}
	abs, _ := filepath.Abs(path)
	b, err := interview.LoadBank(path)
	return b, abs, err
}

func exists(p string) bool {
	_, err := os.Stat(p)
	return err == nil
}
