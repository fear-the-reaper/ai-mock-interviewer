.PHONY: analyze-replay flow-replay test check-secrets cli dev dev-room dev-room-stable dev-certs mic e2e calibrate backend-install frontend-install latency-report

PY := backend/.venv/bin/python

# Targets that make real model calls in test runs need the owner's explicit flag
# (Agent Platform policy: no automated real calls without it).
require_real_calls = if [ "$(ALLOW_REAL_MODEL_CALLS)" != "1" ]; then \
	echo "$(1): set ALLOW_REAL_MODEL_CALLS=1 (owner only) to run it"; exit 1; fi

backend-install:
	cd backend && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev]"

frontend-install:
	cd frontend && npm install

test: check-secrets
	cd backend && .venv/bin/python -m pytest -q
	@if [ -d frontend ]; then cd frontend && npm test --if-present; fi

cli:
	@cd backend && .venv/bin/python -m app.lm.cli run --bank samples/bank.json --rubric samples/rubric.json --clips clips/

dev:
	@trap 'kill 0' INT TERM; \
	( cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000 ) & \
	( cd frontend && npm run dev -- --port 5173 ) & \
	wait

# Binds to all interfaces and uses HTTPS when backend/dev-certs/ exists (see backend/README.md
# "Dev room on WSL"): browsers allow the microphone only on https or localhost, and loopback is
# unreliable under WSL mirrored networking.
dev-room:
	@if [ -f backend/dev-certs/cert.pem ]; then \
	  echo "open https://$$(hostname -I | cut -d' ' -f1):8000/dev  (accept the self-signed certificate)"; \
	  cd backend && DEV_ROOM=1 .venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 \
	    --ssl-keyfile dev-certs/key.pem --ssl-certfile dev-certs/cert.pem; \
	else \
	  echo "open http://localhost:8000/dev"; \
	  cd backend && DEV_ROOM=1 .venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000; \
	fi

dev-certs:
	mkdir -p backend/dev-certs && cd backend/dev-certs && openssl req -x509 -newkey rsa:2048 -nodes \
	  -keyout key.pem -out cert.pem -days 365 -subj "/CN=ai-mock-interview-dev" \
	  -addext "subjectAltName=IP:$$(hostname -I | cut -d' ' -f1),IP:127.0.0.1,DNS:localhost"

mic:
	cd backend && .venv/bin/python -m scripts.mic_client   # bank/rubric from DEV_BANK / DEV_RUBRIC

# Runs against `make dev` (or E2E_BASE_URL / E2E_API_URL). Backend env for the suite:
#   INACTIVITY_WARN_S=15 INACTIVITY_CANCEL_S=30 LM_FAKE=1 DEV_ROOM=0  (Live is real; see tests/e2e/README.md
#   for why the warn threshold must sit between the fixture's 13 s silent gap and its 19.25 s of speech)
# Test user: E2E_EMAIL / E2E_PASSWORD, or a throwaway user is created and deleted per run.
# Real Vertex calls (Gemini Live through the backend; the backend refuses Live under LM_FAKE=1
# unless it also runs with ALLOW_REAL_MODEL_CALLS=1): owner only, `make e2e ALLOW_REAL_MODEL_CALLS=1`.
e2e:
	@$(call require_real_calls,make e2e drives real Gemini Live through the backend)
	cd tests/e2e && npm install --no-audit --no-fund && npx playwright test

# Real model calls (temperature 0) after prompt changes: owner only, `make calibrate ALLOW_REAL_MODEL_CALLS=1`.
calibrate:
	@$(call require_real_calls,make calibrate makes real Gemini Flash calls)
	cd backend && CALIBRATE=1 LM_FAKE=0 ALLOW_REAL_MODEL_CALLS=1 .venv/bin/python -m pytest -q -rA tests/test_calibration.py

check-secrets:
	./scripts/check_secrets.sh

# Same as dev-room but without --reload: use this during a test round while agents edit backend/,
# so file changes don't restart the server mid-interview.
dev-room-stable:
	@echo "open http://localhost:8000/dev"
	cd backend && DEV_ROOM=1 .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

# Markdown latency baseline from the per-interview logs (AMI-24); no model calls.
latency-report:
	cd backend && .venv/bin/python -m scripts.latency_report

# Run analyze-v6 (AMI-45; --version v5 / v4 for the earlier ones) once on a saved report: one real Gemini Flash call, owner only. Example:
#   make analyze-replay ALLOW_REAL_MODEL_CALLS=1 REPORT=logs/interviews/<file>.report.json \
#     ARGS="--name Sam --title 'General interview' --previous <older>.report.json"
analyze-replay:
	@$(call require_real_calls,make analyze-replay makes a real Gemini Flash call)
	cd backend && ALLOW_REAL_MODEL_CALLS=1 .venv/bin/python -m scripts.analyze_replay $(ARGS) $(REPORT)

# Re-render flow-v4 on recorded interviews (profile and notes rebuilt from the transcripts) and
# print the old vs new transition lines. Real model calls, owner only. Example:
#   make flow-replay ALLOW_REAL_MODEL_CALLS=1 LOGS="logs/interviews/a.log logs/interviews/b.log" ARGS="--name Hussain -n 2"
flow-replay:
	@$(call require_real_calls,make flow-replay makes real Gemini Flash calls)
	cd backend && ALLOW_REAL_MODEL_CALLS=1 .venv/bin/python -m scripts.flow_replay $(ARGS) $(LOGS)
