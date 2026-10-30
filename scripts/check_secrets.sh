#!/usr/bin/env bash
# Fails if anything that looks like a credential is committed to the codebase.
# Rule: no hardcoded credentials anywhere. Secrets live only in backend/.env / frontend/.env
# and, on the VM, deploy/.env.production (all git-ignored) or the process environment. See CLAUDE.md.
set -euo pipefail
cd "$(dirname "$0")/.."

PATTERNS=(
  'ya29\.[0-9A-Za-z_-]{20,}'                       # Google OAuth access token
  'AIza[0-9A-Za-z_-]{30,}'                          # Google API key
  '-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY'  # private keys
  'eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}'     # JWT
  'sk-[A-Za-z0-9]{20,}'                             # generic API key
  'sbp_[0-9a-f]{20,}'                               # Supabase personal token
  '(SUPABASE_SERVICE_KEY|SUPABASE_JWT_SECRET|GOOGLE_APPLICATION_CREDENTIALS|API_KEY|SECRET_KEY|PASSWORD)\s*[=:]\s*["'"'"']?[A-Za-z0-9_./+-]{16,}' # assigned secret values
)
EXCLUDES=(--exclude-dir=.venv --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=logs
          --exclude-dir=.playwright-mcp --exclude-dir=dev-certs --exclude-dir=.pytest_cache
          --exclude-dir=.mypy_cache --exclude-dir=.ruff_cache --exclude-dir=__pycache__
          --exclude=.env --exclude=.env.production --exclude='*.pem' --exclude=check_secrets.sh)

status=0
for p in "${PATTERNS[@]}"; do
  if hits=$(grep -rEn "${EXCLUDES[@]}" -- "$p" . 2>/dev/null); then
    echo "possible hardcoded credential (pattern: $p):"
    echo "$hits" | head -20
    status=1
  fi
done
# .env files must never be tracked
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  if tracked=$(git ls-files | grep -E '(^|/)\.env(\.production)?$'); then
    echo "tracked .env file(s): $tracked"; status=1
  fi
fi
[ $status -eq 0 ] && echo "check-secrets: clean"
exit $status
