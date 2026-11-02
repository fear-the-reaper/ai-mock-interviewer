// Package config holds the settings, read from the process environment with the same names
// and defaults as backend/app/config.py. Phase 1 reads only what the dev room and the media
// path use; PORT_PLAN.md lists the rest.
//
// No .env file is read in phase 1: nothing here needs a secret (the dev room has no auth, the
// fake Live none, and the Vertex Live client uses Application Default Credentials).
package config

import (
	"os"
	"strconv"
	"strings"
)

// Settings mirrors the Python Settings fields the Go backend uses.
type Settings struct {
	Env                     string
	Host                    string
	Port                    int
	IceServers              string
	MaxConcurrentInterviews int
	GoogleCloudProject      string
	GoogleCloudLocation     string
	LiveModel               string
	InactivityWarnS         float64
	InactivityCancelS       float64
	VADSilenceMS            int
	MicEnergyThreshold      float64
	LMFake                  bool
	LogLevel                string
	DevRoom                 bool
	DevBank                 string
	NextLineBlocking        bool
	AnswerBufferMaxS        float64
	InterviewLogs           bool
	LogDir                  string
	VoicePrompt             string
	AllowRealModelCalls     bool
	// LiveMode picks the Live implementation: "fake" (tests/load/fake_live.py's behaviour,
	// in process) or "vertex" (google.golang.org/genai against Vertex AI; owner only).
	LiveMode string
}

// Load reads the environment.
func Load() Settings {
	return Settings{
		Env:                     str("ENV", "development"),
		Host:                    str("HOST", "127.0.0.1"),
		Port:                    integer("PORT", 8000),
		IceServers:              str("ICE_SERVERS", ""),
		MaxConcurrentInterviews: integer("MAX_CONCURRENT_INTERVIEWS", 0),
		GoogleCloudProject:      str("GOOGLE_CLOUD_PROJECT", ""),
		GoogleCloudLocation:     str("GOOGLE_CLOUD_LOCATION", "us-central1"),
		LiveModel:               str("LIVE_MODEL", "gemini-3.8-live"),
		InactivityWarnS:         float("INACTIVITY_WARN_S", 60),
		InactivityCancelS:       float("INACTIVITY_CANCEL_S", 120),
		VADSilenceMS:            integer("VAD_SILENCE_MS", 2000),
		MicEnergyThreshold:      float("MIC_ENERGY_THRESHOLD", 0.01),
		LMFake:                  boolean("LM_FAKE", false),
		LogLevel:                str("LOG_LEVEL", "INFO"),
		DevRoom:                 boolean("DEV_ROOM", false),
		DevBank:                 str("DEV_BANK", "samples/general-bank-v2.json"),
		NextLineBlocking:        boolean("NEXT_LINE_BLOCKING", false),
		AnswerBufferMaxS:        float("ANSWER_BUFFER_MAX_S", 180),
		InterviewLogs:           boolean("INTERVIEW_LOGS", true),
		LogDir:                  str("LOG_DIR", "logs"),
		VoicePrompt:             str("VOICE_PROMPT", "v3"),
		AllowRealModelCalls:     boolean("ALLOW_REAL_MODEL_CALLS", false),
		LiveMode:                strings.ToLower(str("LIVE_MODE", "fake")),
	}
}

// Production is ENV=production (case-insensitive), as netconfig.is_production.
func (s Settings) Production() bool { return strings.EqualFold(strings.TrimSpace(s.Env), "production") }

func str(key, def string) string {
	if v, ok := os.LookupEnv(key); ok {
		return v
	}
	return def
}

func integer(key string, def int) int {
	v, ok := os.LookupEnv(key)
	if !ok || strings.TrimSpace(v) == "" {
		return def
	}
	n, err := strconv.Atoi(strings.TrimSpace(v))
	if err != nil {
		return def
	}
	return n
}

func float(key string, def float64) float64 {
	v, ok := os.LookupEnv(key)
	if !ok || strings.TrimSpace(v) == "" {
		return def
	}
	f, err := strconv.ParseFloat(strings.TrimSpace(v), 64)
	if err != nil {
		return def
	}
	return f
}

// Bool parses a flag the way pydantic does: 1/true/yes/on and 0/false/no/off (any case).
func Bool(v string, def bool) bool {
	switch strings.ToLower(strings.TrimSpace(v)) {
	case "1", "true", "yes", "on", "y", "t":
		return true
	case "0", "false", "no", "off", "n", "f", "":
		return false
	}
	return def
}

func boolean(key string, def bool) bool {
	v, ok := os.LookupEnv(key)
	if !ok {
		return def
	}
	return Bool(v, def)
}
