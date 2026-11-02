package fakelive

import (
	"os"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
)

func testSettings() config.Settings {
	s := config.Load()
	s.VADSilenceMS, s.VoicePrompt = 2000, "v3"
	return s
}

func writeFile(path string, b []byte) error { return os.WriteFile(path, b, 0o644) }
