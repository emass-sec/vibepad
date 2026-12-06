# VibePad

A simple, self-hostable notes app: create, list, edit and share notes.

Built with FastAPI, SQLAlchemy and PostgreSQL (backend), React, Vite and Tailwind CSS (frontend), and runs on any Docker host (images in any OCI registry), with Cloudflare Tunnel and Workers in front.

## Quick start (Docker)

```bash
cp .env.example .env      # then set a real POSTGRES_PASSWORD (keep it in sync with DATABASE_URL)
docker compose up --build
```

- Frontend: http://localhost:5173
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

The backend container runs `alembic upgrade head` on start.

## Local development (without Docker for the apps)

Run only Postgres in Docker, and the apps directly:

```bash
docker compose up db        # terminal 1: Postgres only
cd backend && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:app --reload   # terminal 2
cd frontend && npm install && npm run dev                                                      # terminal 3
```

The backend needs `DATABASE_URL` (see `.env.example`) and, for plain-http runs outside Docker,
`COOKIE_SECURE=false`. The frontend reads `VITE_API_BASE_URL`. Details: [development](docs/development.md).

## Sharing notes

Owners can mark a note public. Every signed-in user can read public notes in a read-only
"Shared with everyone" section (`GET /notes/shared`, newest first, author username only); editing
and deleting stay owner-only. Details: [architecture](docs/architecture.md#sharing-notes).

## Accounts and authentication

Sign up with just a username and password (6-128 characters, no email), hashed with argon2id.
Sessions are stored server-side in Postgres and sent in an `HttpOnly; Secure; SameSite=Lax` cookie.
Every note has an owner and other users' notes return 404; logins are rate-limited and errors are
generic. Details: [architecture](docs/architecture.md#accounts-and-authentication).

## Signup modes, invites and admins

`SIGNUP_MODE` is `open`, `invite` or `closed` (production uses `invite`). Admins create invite codes
like `K7MQ-3XWD`: single-use by default, expiring after 7 days, stored only as a hash. Admin rights
are granted from the command line only (`python -m app.cli make-admin USERNAME`, run on the
server), and passwords are reset the same way (`python -m app.cli set-password USERNAME`,
interactive). Details: [architecture](docs/architecture.md#signup-modes-invites-and-admins) and
[self-hosting](docs/self-hosting.md#6-first-admin-and-invites).

## Checks

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest
cd frontend && npm run lint && npm run build
```

Backend tests use in-memory SQLite, so no database is required. CI runs the same checks on every
pull request.

## Migrations

Alembic migrations run automatically every time the backend container starts. Create
one with `cd backend && uv run alembic revision --autogenerate -m "describe change"`.
Details: [development](docs/development.md#migrations).

## Releases and self-hosting

A `v*` tag runs `.github/workflows/release.yml`: the checks above, a linux/amd64 backend image build
and a boot test against Postgres. It pushes the image only if the `REGISTRY` and `IMAGE_NAME` repo
variables are set, so a fork can publish to GHCR, Docker Hub or any other OCI registry.

To run your own instance on any Linux host with Docker, use `deploy/docker-compose.selfhost.yml`
with a Cloudflare Tunnel for the API and a Cloudflare Worker for the frontend.
Details: [self-hosting](docs/self-hosting.md).

## Documentation

- [Architecture](docs/architecture.md): repository layout, tech stack, request flow, accounts and
  authentication, sharing, signup modes, invites and admins
- [Self-hosting](docs/self-hosting.md): running your own instance, first admin, upgrades, rollback,
  rotating the database password, Postgres major upgrades
- [Theming](docs/theming.md): theme colors, note color labels and how to change them
- [Development](docs/development.md): running without Docker, checks, migrations, configuration
- [Contributing](CONTRIBUTING.md) · [License](LICENSE) (MIT)
