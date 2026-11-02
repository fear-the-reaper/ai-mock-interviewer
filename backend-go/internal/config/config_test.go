package config

import "testing"

func TestBool(t *testing.T) {
	tests := []struct {
		in   string
		def  bool
		want bool
	}{
		{"1", false, true}, {"true", false, true}, {"YES", false, true}, {"on", false, true},
		{"0", true, false}, {"false", true, false}, {"No", true, false}, {"off", true, false},
		{"", true, false}, {"  1 ", false, true}, {"maybe", true, true}, {"maybe", false, false},
	}
	for _, tt := range tests {
		t.Run(tt.in, func(t *testing.T) {
			if got := Bool(tt.in, tt.def); got != tt.want {
				t.Fatalf("Bool(%q, %v) = %v, want %v", tt.in, tt.def, got, tt.want)
			}
		})
	}
}

func TestLoadDefaultsMatchThePythonSettings(t *testing.T) {
	for _, k := range []string{"ENV", "PORT", "MAX_CONCURRENT_INTERVIEWS", "INACTIVITY_WARN_S", "INACTIVITY_CANCEL_S",
		"VAD_SILENCE_MS", "MIC_ENERGY_THRESHOLD", "LM_FAKE", "DEV_ROOM", "INTERVIEW_LOGS", "LIVE_MODE",
		"LIVE_MODEL", "VOICE_PROMPT", "ALLOW_REAL_MODEL_CALLS", "ANSWER_BUFFER_MAX_S"} {
		t.Setenv(k, "")
	}
	s := Load()
	tests := []struct {
		name      string
		got, want any
	}{
		{"port", s.Port, 8000},
		{"cap", s.MaxConcurrentInterviews, 0},
		{"warn", s.InactivityWarnS, 60.0},
		{"cancel", s.InactivityCancelS, 120.0},
		{"vad", s.VADSilenceMS, 2000},
		{"mic threshold", s.MicEnergyThreshold, 0.01},
		{"answer buffer", s.AnswerBufferMaxS, 180.0},
		{"live mode", s.LiveMode, ""}, // set empty above: an empty value is taken as given
		{"real calls", s.AllowRealModelCalls, false},
		{"production", s.Production(), false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if tt.got != tt.want {
				t.Fatalf("%v, want %v", tt.got, tt.want)
			}
		})
	}
}

func TestLoadReadsOverrides(t *testing.T) {
	t.Setenv("ENV", " Production ")
	t.Setenv("PORT", "9001")
	t.Setenv("INACTIVITY_WARN_S", "5.5")
	t.Setenv("DEV_ROOM", "1")
	t.Setenv("LIVE_MODE", "VERTEX")
	t.Setenv("VAD_SILENCE_MS", "not a number")
	s := Load()
	if !s.Production() || s.Port != 9001 || s.InactivityWarnS != 5.5 || !s.DevRoom || s.LiveMode != "vertex" ||
		s.VADSilenceMS != 2000 {
		t.Fatalf("settings %+v", s)
	}
}
