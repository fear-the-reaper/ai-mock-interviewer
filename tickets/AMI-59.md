Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owner: Backend

# AMI-59: Profile and cut the backend CPU per interview (5 pts)

## Summary

AMI-57 (`tests/load/RESULTS.md`) measured about **0.18 vCPU per interview** in the backend process, growing linearly, with the Gemini side faked. That is a lot for one audio call, and it caps the deployed VM at one interview. The backend is a single Python process with one event loop, so even a bigger VM is capped at about one core unless the per-interview cost comes down. The owner needs at least 4 simultaneous interviews.

This ticket finds where the CPU goes and cuts it without changing behaviour. **Goal: at least 40% less backend CPU time per interview-minute** on the AMI-57 harness, same settings, before against after.

## Method

1. **Baseline** with the AMI-57 harness locally (see `tests/load/README.md`): N=1 and N=3, each held for 5 minutes.
   - Measure the backend process's CPU time (user + sys from `/proc/<pid>/stat`) per interview-minute, not CPU %. WSL host load makes the percentage noisy.
   - Repeat each run twice and report both.
2. **Profile** with `py-spy record` (a dev tool; use `uvx py-spy` or a dev dependency, not a runtime dependency) during an N=3 run. Produce a flame graph and the top 15 self-time functions.
3. **Cut** the top costs, re-measuring after each change. Candidates to check; they are not prescriptions, so follow the profile:
   - **Logging:** DEBUG lines built or formatted per audio frame. The per-interview DEBUG file handler means every DEBUG record is formatted and written. Look at f-strings evaluated before the level check, and at the AMI-56 verbose `[rtc]`/`[ws]` lines.
   - **Audio conversion per 20 ms frame:** `av` resampler instances, numpy array churn, bytes copies, and mic-energy RMS.
   - **Opus encoder settings** for the outbound track.
   - **Per-frame asyncio overhead:** queue hops, task creation and timers.
4. **After:** the same runs as the baseline, locally only. Don't run the AMI-57 VM procedure: it needs production downtime, and the Manager schedules the VM re-run after the resize.

## Rules

- **No behaviour change.**
  - Same audio formats and timing: frame pacing, the transcript gate (`LIVE_GATE_HOLD_MS`), VAD and inactivity behaviour.
  - Same events to the client.
  - Every existing test stays green unchanged, except tests that assert on log text a change intentionally replaces. List each of those.
- **The logs keep their information (CLAUDE.md rule 5; the owner asked for verbose logs in AMI-56).**
  - Per-frame lines may become periodic summaries, for example one `[rtc]` line per second with frame counts, gaps and levels, but nothing the owner reads may disappear.
  - List every changed or merged log line, with its replacement, in the Done note.
- **No Gemini or Live calls (rule 8).** Only the fake harness and the fake LM.
- **`tests/load/` is QA's.** Run it, don't change it. If it needs a change to measure something, report it to the Manager.
- **No credentials** anywhere (rule 1).

## Acceptance Criteria

- [ ] A "CPU per interview" section in `tests/load/RESULTS.md` (Backend may append this one section) containing:
  - the baseline and after tables: CPU s per interview-minute at N=1 and N=3, two runs each;
  - the top 15 functions before and after;
  - the change list with the saving attributed to each change.
- [ ] Backend CPU per interview-minute down by ≥ 40%. If the profile shows that is not reachable without a behaviour change, stop. Report what is left and what it would take, instead of changing behaviour.
- [ ] Every changed log line is listed. One `DECISIONS.md` line per choice.
- [ ] `make test`, ruff, mypy and `scripts/check_secrets.sh` are clean.
- [ ] Done after AMI-58 (Backend works sequentially).
