"""Create or delete an e2e Supabase user with the backend's secret key (never in browser code).

Run from backend/ with its venv so app.config reads backend/.env:
  .venv/bin/python ../tests/e2e/ensure_user.py create   # E2E_EMAIL / E2E_PASSWORD / E2E_FULL_NAME
  .venv/bin/python ../tests/e2e/ensure_user.py create --no-name     # profile row, no token name
  .venv/bin/python ../tests/e2e/ensure_user.py create --no-profile  # a name, no profile row (gate)
  .venv/bin/python ../tests/e2e/ensure_user.py delete
Prints only "ok"/errors; no credentials are echoed.
"""

from __future__ import annotations

import os
import sys

from supabase import create_client

from app.config import get_settings


def _find_user(admin, email: str):  # type: ignore[no-untyped-def]
    """list_users() returns one page (50 users); walk the pages so an existing E2E_EMAIL user
    is found even when earlier aborted runs left throwaway users behind."""
    for page in range(1, 41):
        users = admin.list_users(page=page, per_page=100)
        for u in users:
            if u.email == email:
                return u
        if len(users) < 100:
            return None
    return None


def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else "create"
    no_name = "--no-name" in sys.argv[2:]
    no_profile = "--no-profile" in sys.argv[2:]
    email, password = os.environ.get("E2E_EMAIL", ""), os.environ.get("E2E_PASSWORD", "")
    if not email or not password:
        print("E2E_EMAIL and E2E_PASSWORD must be set", file=sys.stderr)
        return 2
    s = get_settings()
    key = getattr(s, "SUPABASE_SECRET_KEY", "") or s.SUPABASE_SERVICE_KEY
    if not s.SUPABASE_URL or not key:
        print(
            "backend/.env needs SUPABASE_URL and SUPABASE_SECRET_KEY/SUPABASE_SERVICE_KEY",
            file=sys.stderr,
        )
        return 2
    client = create_client(s.SUPABASE_URL, key)
    admin = client.auth.admin
    existing = _find_user(admin, email)
    if action == "delete":
        if existing:
            admin.delete_user(existing.id)
        print("ok")
        return 0
    # Wave 10 (docs/wave10-product.md §1): an account carries first_name, last_name, full_name,
    # date_of_birth and country in user metadata, and a public.profiles row (written here with the
    # service key; RLS would also let the user write it). The interviewer greets by first_name.
    # global-setup.ts passes E2E_FULL_NAME from env.ts (the single source the specs also read).
    first, _, last = os.environ.get("E2E_FULL_NAME", "Avery Quinn").strip().partition(" ")
    profile = {
        "first_name": first,
        "last_name": last or "Tester",
        "date_of_birth": "1990-01-15",
        "country": "GB",
    }
    meta: dict[str, str | None] = {**profile, "full_name": f"{first} {profile['last_name']}"}
    if no_name:
        # A profile row but no name in the token: POST /sessions answers 422 name_required (spec
        # 07). Supabase merges metadata, so the name keys are cleared explicitly.
        meta = {"first_name": None, "last_name": None, "full_name": None}
    if no_profile:
        # A name but no profile row, and too little metadata for the app to create one itself:
        # every page sends this account to /profile/complete (spec 11).
        meta = {
            "full_name": meta["full_name"],
            "first_name": None,
            "last_name": None,
            "date_of_birth": None,
            "country": None,
        }
    if existing:
        user_id = existing.id
        admin.update_user_by_id(
            user_id, {"password": password, "email_confirm": True, "user_metadata": meta}
        )
    else:
        created = admin.create_user(
            {
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {k: v for k, v in meta.items() if v is not None},
            }
        )
        user_id = created.user.id
    if no_profile:
        client.table("profiles").delete().eq("id", str(user_id)).execute()
    else:
        client.table("profiles").upsert({"id": str(user_id), **profile}).execute()
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
