Overview Document: ai-mock-interviewer-build-2.md
Implementation Plan: IMPLEMENTATION_PLAN.md
Owners: Backend (server cap), Frontend (busy state in the room)

# AMI-58: Cap simultaneous interviews; a "busy" state instead of degraded audio (3 pts)

## Summary

AMI-57 measured the deployed e2-micro. One interview passes. Two fail once the CPU burst runs out, about 2 minutes in, and then both candidates get late audio and an 8 s wait for Maya. Nothing in the code limits concurrent interviews today. This ticket adds a server-side cap. A candidate who arrives when the cap is reached is told to try again in a few minutes, and the interviews already running are not degraded. Production starts with a cap of 1; it will be raised after AMI-59 and a resize.

## Contract (pinned here so both sides can start; Backend copies it into Shared Contracts)

- **Setting:** `MAX_CONCURRENT_INTERVIEWS: int = 0`, where 0 means no cap (the local default, so dev and e2e are unchanged).
  - `deploy/.env.production.example` sets it to `1`, with a comment pointing to `tests/load/RESULTS.md`.
  - The Manager sets it on the VM at deploy time.
- **Slot:** one process-wide count, shared by `/ws/call` and the dev room.
  - A slot is taken only after `/ws/call` has passed every existing check: auth, ownership, `IN_PROGRESS` and the name. In the dev room it is taken after `hello` arrives with a valid name.
  - It is released in a `finally` when `run_session` returns, whatever the reason: normal end, abort, inactivity cancel, disconnect or crash.
  - Taking and releasing a slot is atomic under asyncio, so two sockets arriving together cannot both take the last slot.
- **Refusal:**
  - When no slot is free the socket closes with **4429**, reason `interviewer busy`.
  - Nothing is started: no Brain, no Live session, no interview log.
  - The session row is **not** changed and stays `IN_PROGRESS`, so the same `session_id` can reconnect.
- **Logs:**
  - `[ws]` INFO when a slot is taken and when it is released, with `in use / cap` and the session id.
  - `[ws]` WARNING for a refusal, with the session id and `in use / cap`.
  - The cap value is logged at startup next to the existing production settings.

## Backend acceptance criteria

- [ ] The setting, slot and refusal follow the contract above. `call.py`'s docstring lists 4429.
- [ ] The slot is released on every exit path. Tests cover:
  - a normal end;
  - a client disconnect mid-interview;
  - an exception inside `run_session`;
  - a refusal, which must not leak a slot;
  - two sockets racing for one slot;
  - cap 0 meaning unlimited;
  - a refusal leaving the session row `IN_PROGRESS`, after which a later reconnect with the same `session_id` succeeds once a slot is free.
- [ ] Contract pinned in `IMPLEMENTATION_PLAN.md` Shared Contracts. One `DECISIONS.md` line per choice.
- [ ] No Gemini or Live calls (rule 8). `make test`, ruff, mypy and `scripts/check_secrets.sh` are clean.

## Frontend acceptance criteria

- [ ] **The room handles close 4429:**
  - a new `closeReason: 'busy'` in `room.ts`, next to `name_required` and `unreachable`;
  - `MeetingRoom.svelte` shows a calm, centred state: "Maya is in another interview right now. Try again in a few minutes.";
  - a **Try again** button reconnects with the same `session_id` (mic permission is not asked again if already granted), and a link goes back to the interviews page;
  - the style follows `docs/design/redesign.md` and the existing `unreachable` state. No new colours or components unless needed.
- [ ] Busy is not an error: no red, and nothing marks the session as failed on the client. The client log keeps `[ws] closed (4429): interviewer busy`.
- [ ] Tests for `socketClosed(…, 4429)`, the busy state rendering, and Try again reconnecting with the same session id.
- [ ] `npm run check`, `npm run lint` and the frontend tests pass.

## Out of scope

Queueing or waiting lists, a capacity endpoint, and showing the busy state before the room is entered.
