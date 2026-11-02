from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # AMI-53 (app/netconfig.py): "production" turns on the production defaults and refuses
    # DEV_ROOM=1 and LM_FAKE=1 at startup.
    ENV: str = "development"
    # Browser origins allowed by CORS, comma-separated (production: the Pages URL, https only).
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    # WebRTC STUN/TURN servers, a JSON list of {urls, username?, credential?}, for aiortc and
    # (via GET /api/rtc/config) the browser. Empty: Google STUN in production, none locally.
    ICE_SERVERS: str = ""
    # AMI-58: the most interviews this process runs at once; the next is refused with close 4429
    # "interviewer busy" before anything starts. 0 = no cap (local default). Production: 1 for
    # the e2-micro (tests/load/RESULTS.md).
    MAX_CONCURRENT_INTERVIEWS: int = 0
    GOOGLE_CLOUD_PROJECT: str = ""
    GOOGLE_CLOUD_LOCATION: str = "us-central1"
    LM_LOCATION: str = ""  # Flash calls; empty = GOOGLE_CLOUD_LOCATION ("global" for 3.x Flash)
    LM_MODEL: str = "gemini-flash-latest"
    LIVE_MODEL: str = "gemini-3.8-live"
    SUPABASE_URL: str = ""
    # Server-side key for supabase-py (runs as service_role, bypasses RLS). Supabase's current
    # naming is the secret key `sb_secret_...`; the legacy `service_role` JWT still works until
    # it is disabled. Either variable is accepted; SUPABASE_SECRET_KEY wins.
    SUPABASE_SECRET_KEY: str = ""
    SUPABASE_SERVICE_KEY: str = ""
    # Legacy HS256 JWT secret; optional once the project uses JWT signing keys (ES256/RS256 via
    # <SUPABASE_URL>/auth/v1/.well-known/jwks.json). Override the JWKS URL only for tests/proxies.
    SUPABASE_JWT_SECRET: str = ""
    SUPABASE_JWKS_URL: str = ""
    # Clock skew tolerance for iat/nbf/exp when verifying Supabase tokens (e2e bug 1: a machine
    # ~1 s behind Supabase got "token is not yet valid (iat)" right after sign-in).
    JWT_LEEWAY_S: float = 10
    INACTIVITY_WARN_S: float = 60
    INACTIVITY_CANCEL_S: float = 120
    VAD_SILENCE_MS: int = 2000
    # Live delivers the input transcription only at the end of an utterance, so the inactivity
    # clock also resets on raw mic energy (document, "Inactivity"): RMS of 16 kHz int16 PCM,
    # normalised to 0..1. Speech is typically 0.02-0.2, room noise under 0.005. 0 disables.
    MIC_ENERGY_THRESHOLD: float = 0.01
    LM_TIMEOUT_S: float = 20
    GRADE_TIMEOUT_S: float = 60
    # BUGS.md #15: the final analysis has its own per-attempt timeout (its input carries every
    # earlier session, about 18 s on 26 Oct), and one more attempt after the call if it failed.
    ANALYSIS_TIMEOUT_S: float = 60
    ANALYSIS_RETRY_TIMEOUT_S: float = 120
    LM_FAKE: bool = False
    LOG_LEVEL: str = "INFO"
    DEV_ROOM: bool = False
    # Interview content for the dev room and `make mic` (relative to backend/ unless absolute).
    DEV_BANK: str = "samples/general-bank-v2.json"  # intro + feedback stages (AMI-30)
    DEV_RUBRIC: str = "samples/general-rubric.json"
    # Document fallback: declare next_line blocking (no NON_BLOCKING / WHEN_IDLE) if Live keeps
    # filling the gap or re-calling the tool before speaking the line.
    NEXT_LINE_BLOCKING: bool = False
    LM_WARM_UP: bool = True  # one tiny model call at startup so the first Check/Flow is fast
    ANSWER_BUFFER_MAX_S: float = 180  # safety cap on the per-answer mic buffer
    # Once Check has answered, Flow gets until this deadline (from the start of the decision);
    # after it the bank's raw next question is used (document fallback) instead of waiting.
    DECISION_DEADLINE_S: float = 12
    # Per-interview DEBUG log files + summary/report JSON under LOG_DIR/interviews/.
    INTERVIEW_LOGS: bool = True
    LOG_DIR: str = "logs"  # relative to backend/ unless absolute
    # Thought-process inputs (AMI-25). "text" = Live's input transcript of the answer (fast),
    # with audio fallback when the transcript is missing or implausibly short; "audio" = the
    # document's original behaviour. Grading always uses audio.
    CHECK_INPUT: str = "text"
    FLOW_INPUT: str = "text"
    TRANSCRIPT_MIN_WORDS_PER_10S: float = 4  # below this the transcript is distrusted → audio
    # Precompute Flow when a question opens (its inputs are known before the answer ends).
    SPECULATIVE_FLOW: bool = True
    # AMI-28: "fresh" runs Flow on every answer in parallel with Check (the document's design)
    # so the transition can build on what was just said; the speculative line is then only the
    # deadline fallback. "speculative" restores AMI-25 (precomputed line used on move_on).
    FLOW_MODE: str = "fresh"
    # Flow prompt for transcript input: "v4.1" (v4 refined 2026-10-24: no "or anywhere else", no
    # contradicting anchors, the name only at a sentence start, varied openings), "v4" (rewords
    # every question and builds on a concrete detail; owner-ordered 2026-10-23), "v3" or "v2".
    # flow-v5 (AMI-38): flow-v4.1's task under the interviewer persona layer.
    FLOW_PROMPT: str = "v5"
    # docs/interview-stages.md: check-v3 adds the candidate context and a per-answer note;
    # voice-v2 adds "[feedback ready]". AMI-38: check-v4 and voice-v3 put those under the
    # interviewer persona layer. Older versions stay selectable for A/B.
    CHECK_PROMPT: str = "v4"
    VOICE_PROMPT: str = "v3"
    # AMI-26: thinking budget for the live-path calls (Check, Flow); -1 = the model's default.
    # docs/latency-report.md: text Check 2.6 s → 1.38 s p50 at 0 with unchanged decisions.
    # Grading and the final analysis always keep the model's default.
    LIVE_THINKING_BUDGET: int = 0
    # AMI-31: the bridge holds the first audio of the Brain's line until Live's output transcript
    # shows it is that line (it arrived with the first audio in 342 of 344 recorded turns, and in
    # all 15 placeholder turns); after this long without a transcript the audio is forwarded and
    # checked when the transcript comes.
    LIVE_GATE_HOLD_MS: int = 300
    # AMI-38/41/43: the spoken analysis under the persona, with the interview summary, progress
    # across attempts and (v4) the redesigned report's details; "v3" and "v2" stay selectable.
    # AMI-44/45: v6 gets every earlier completed session (up to 20) and the open improvement
    # areas; v5 (the last 3 attempts plus 5 others), v4, v3 and v2 stay selectable.
    ANALYZE_PROMPT: str = "v6"
    # Rate limits (429 RESOURCE_EXHAUSTED) are retried on LM_MODEL only: exponential backoff with
    # jitter (BACKOFF_S, doubled per 429 up to BACKOFF_MAX_S), at most MAX_RETRIES times and only
    # while the call's deadline leaves room. The model never changes by default. LM_FALLBACK_MODEL
    # (empty = off) re-enables sending a call once to another model after a second 429; it must
    # not be used to get around quota.
    LM_FALLBACK_MODEL: str = ""
    LM_FALLBACK_LOCATION: str = "global"
    LM_RATE_LIMIT_BACKOFF_S: float = 0.5
    LM_RATE_LIMIT_BACKOFF_MAX_S: float = 4.0
    LM_RATE_LIMIT_MAX_RETRIES: int = 4
    # The owner's explicit opt-in for real model calls from test paths. With LM_FAKE=1 nothing
    # may reach Vertex: Live has no fake, so Live sessions are refused unless this is set (e2e).
    # `make e2e` and `make calibrate` refuse to run without it; pytest blocks genai.Client
    # unless it is set together with CALIBRATE=1.
    ALLOW_REAL_MODEL_CALLS: bool = False
    # The candidate's name (from their profile, never from the transcript) may be used at most
    # once every this many interviewer lines; the greeting counts as a use.
    NAME_EVERY_N_LINES: int = 3

    @property
    def lm_location(self) -> str:
        return self.LM_LOCATION or self.GOOGLE_CLOUD_LOCATION

    @property
    def supabase_server_key(self) -> str:
        return self.SUPABASE_SECRET_KEY or self.SUPABASE_SERVICE_KEY

    @property
    def supabase_jwks_url(self) -> str:
        if self.SUPABASE_JWKS_URL:
            return self.SUPABASE_JWKS_URL
        if not self.SUPABASE_URL:
            return ""
        return self.SUPABASE_URL.rstrip("/") + "/auth/v1/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
