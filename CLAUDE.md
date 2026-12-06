# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Layout

- `backend/` — FastAPI + SQLAlchemy + Alembic + Postgres, managed with uv (Python 3.12)
- `frontend/` — React + Vite + TypeScript (npm, lint with oxlint); `wrangler.jsonc` deploys `dist/` as a Cloudflare Worker with static assets (SPA fallback, no Worker script)
- `docker-compose.yml` — local dev stack; `deploy/docker-compose.selfhost.yml` — generic production stack for self-hosters (image, CORS origins and secrets from `.env`)
- `docs/` — `architecture.md` (tech stack, request flow, auth, sharing, invites), `self-hosting.md`, `theming.md`, `development.md`; the README is only an intro, quick start and links
- `.github/workflows/` — `ci.yml` (PRs) and `release.yml` (`v*` tags)
- When you add or remove a major dependency (framework, ORM, UI library, hosting/infra component), update the "Tech stack" section of `docs/architecture.md` in the same change (the README only has a one-line summary; touch it only if the overall stack changes).

## Commands

Backend (run in `backend/`):
```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest                                   # all tests
uv run pytest tests/test_notes.py::test_name    # single test
uv run alembic revision --autogenerate -m "msg"
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Frontend (run in `frontend/`): `npm ci`, `npm run dev`, `npm run lint`, `npm run build` (runs `tsc -b` then Vite).

Local stack: `cp .env.example .env`, set a real `POSTGRES_PASSWORD` (keep it in sync with `DATABASE_URL`), then `docker compose up --build`. To run only Postgres: `docker compose up db`.

## Architecture notes

- Backend tests use in-memory SQLite by overriding the `get_db` dependency (`tests/conftest.py`), so no Postgres is needed. Avoid Postgres-only SQL in code paths the tests exercise.
- Settings come from env via `app/config.py`. `CORS_ORIGINS` is a comma-separated string; the backend image runs `alembic upgrade head` on every start.
- The frontend reads `VITE_API_BASE_URL`, which Vite bakes in at **build** time (default `http://localhost:8000`). Production builds must set it to the deployment's API origin (e.g. `https://api.example.com`).
- CI (`ci.yml`, PRs) runs backend ruff + pytest and frontend lint + build. Ruff line length is 100.
- Releases: a `v*` tag runs `release.yml`: the same checks, a linux/amd64 backend image build and a boot test against Postgres. It pushes the image only if the `REGISTRY` and `IMAGE_NAME` repo variables are set, then, if the `DISPATCH_REPO` variable is set, fires `repository_dispatch` on that repo with a GitHub App token (forks without it skip). Third-party actions are pinned to commit SHAs (keep the `# vX.Y.Z` comment).

## Theme

- Dark by default with a light mode; palette and accent tokens live in `frontend/src/index.css` (`info`/`danger`/`warning`/`success`/`highlight`, each with `-tint` and `-fg`). Use those tokens and the `Callout`, `ColorBadge` and `Chip` components instead of ad-hoc colors.
- Keep text on WCAG AA: use the `-fg` variants for accent-colored text (raw dark-theme red `#e5484d` is only 4.3:1), and dark ink (not white) on filled dark-theme accents.
- Notes have an optional `color` label (`NoteColor` in `schemas.py` / `api.ts`); `PATCH` with `color: null` clears it while other omitted fields stay unchanged.

## Authentication

- Username + password only (6-128 chars, argon2id via `app/security.py`); no email. Routes are in `app/auth.py`; `CurrentUser` is the dependency that guards routes.
- Server-side sessions in Postgres. The cookie holds a random token; the `sessions` table stores its SHA-256. Cookie is `HttpOnly; Secure; SameSite=Lax`; `COOKIE_SECURE=false` only for local http (set in `docker-compose.yml`).
- Every note query must filter by `owner_id`; another user's note is a 404, never a 403, and `notes.owner_id` is `NOT NULL`: every note must be created with an owner.
- Sharing: `Note.is_public` (default false). `GET /notes/shared` is the only cross-user read; it excludes the caller's own notes, is ordered newest first, and must expose the note's fields (including `color`) plus the author's username only (`SharedNoteRead`); no owner id or other user data. It is declared before `/notes/{note_id}` on purpose. Never loosen `_get_or_404`: viewing/editing/deleting stays owner-only even for public notes.
- Signup modes (`SIGNUP_MODE`: `open`/`invite`/`closed`; code default `invite`, prod = `invite`, local/.env.example = `open`). In `invite` mode `signup` consumes a code via `consume_invite` (`app/invites.py`): one atomic `UPDATE ... WHERE use_count < max_uses AND NOT revoked AND expires_at > now RETURNING`. It runs *before* the user insert and in the same transaction, so a username conflict rolls the use back and username probing needs a valid code. Every invalid-code reason returns the same 403 `Invalid invite code`; never differentiate them.
- Invite codes: only `sha256(normalized code)` is stored; the plaintext exists only in the create response (never log or list it). Format `XXXX-XXXX` from `secrets.choice` over an alphabet without `0/O/1/I/L`.
- Admin: `users.is_admin` is granted only by `python -m app.cli make-admin USERNAME` (in production on the server, see `docs/self-hosting.md`); never add an API/UI for it. Every route under `/admin` must stay on the router guarded by `require_admin` (403 for non-admins; the flag is read from the DB per request). The frontend `AdminRoute`/hidden link are UX only.
- `python -m app.cli set-password USERNAME` (in production from an interactive shell on the server + `docker exec -it`, see `docs/self-hosting.md`): the password is only ever read with `getpass` (never accept it as an argument), it must pass the same `validate_password_length` as signup, it hashes with `hash_password`, and it deletes that user's `AuthSession` rows. It refuses to run without a TTY (getpass would echo), so it can't run through a non-interactive remote command.
- Tests run with `signup_mode="open"` (autouse fixture in `conftest.py`); use the `admin` fixture / `grant_admin` for admin tests and `monkeypatch.setattr(settings, "signup_mode", ...)` for other modes (request `admin` *before* switching modes). `test_invite_concurrency.py` also runs against Postgres when `TEST_DATABASE_URL` is set.
- `hash_password`/`verify_password` hold a slot of a process-wide `threading.BoundedSemaphore` (`PASSWORD_HASH_CONCURRENCY`, default 2); waiting longer than `PASSWORD_HASH_TIMEOUT_SECONDS` raises `PasswordHashBusy`, which `main.py` turns into 503 + `Retry-After` (the CLI exits 1). Acquiring blocks, so call them only from sync routes, `run_in_threadpool` or the CLI, never from `async def` code on the event loop.
- Login/signup rate limits live in the `auth_attempts` table; client IP comes from `CF-Connecting-IP`. Login errors must stay generic ("Invalid account or password").
- CORS uses `allow_credentials=True`, so `CORS_ORIGINS` must stay an explicit list (never `*`). Mutating requests with a non-allowed `Origin` get 403 (`reject_foreign_origins` in `app/main.py`).
- Tests: use the `client` fixture (already logged in as `alice`) or `make_client()` for independent cookie jars; the test base URL is https so the Secure cookie round-trips.
- Frontend uses `react-router` (v8; import from `react-router`, not `react-router-dom`). `api.ts` always sends `credentials: 'include'`; a 401 clears auth state and `ProtectedRoute` redirects to `/login`.

## Public repo rules

- This repository is public. Never commit real domains, cloud account/project IDs, instance or volume IDs, ARNs, secret names of a real deployment, tokens or `.env` files. Docs use `api.example.com` / `app.example.com`; deployment-specific config belongs in the deployer's own (private) setup, not here.
- Always work on a branch and open a PR; never push to `main`.
- Postgres major-version bumps are not tag changes (18+ images refuse data from an older major): they need a dump/restore into a new volume. See `docs/self-hosting.md`.
