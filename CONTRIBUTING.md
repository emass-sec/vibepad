# Contributing to VibePad

Thanks for helping out! Bug reports, fixes and small focused features are all welcome.

## Getting set up

```bash
cp .env.example .env        # set a real POSTGRES_PASSWORD (keep it in sync with DATABASE_URL)
docker compose up --build   # frontend on :5173, API on :8000
```

To run the apps outside Docker, see [docs/development.md](docs/development.md). The backend uses
[uv](https://docs.astral.sh/uv/) and Python 3.12; the frontend uses Node 24 and npm.

## Before you open a pull request

Run the same checks CI runs:

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest
cd frontend && npm run lint && npm run build
```

- Add or update tests for behavior changes. Backend tests use in-memory SQLite, so no database is
  needed; avoid Postgres-only SQL in code paths the tests exercise.
- Schema changes need an Alembic migration (`cd backend && uv run alembic revision --autogenerate -m "..."`).
  Keep migrations backward compatible with the previous release where you can: the old version may
  still be running while a new one rolls out.
- Keep the security rules in [CLAUDE.md](CLAUDE.md) and [docs/architecture.md](docs/architecture.md)
  intact: owner-only note access (another user's note is a 404), generic login errors, explicit CORS
  origins, CLI-only admin grants and password resets, hashed invite codes.
- If you add or remove a major dependency, update the "Tech stack" table in `docs/architecture.md`.
- Update the docs when you change behavior or configuration.

## Pull requests

- Branch from `main` and open a PR. Keep each PR to one topic.
- Describe what changed and why, and how you tested it.
- CI must pass. Pull requests from forks run without secrets, and CI doesn't need any.

## Never commit

- `.env` files, tokens, passwords or keys.
- Real deployment details: domains, cloud account or project IDs, instance IDs, internal hostnames.
  Use `api.example.com` / `app.example.com` in docs and examples.

## Security issues

Please don't report vulnerabilities in public issues. Use GitHub's private vulnerability reporting
(the repository's **Security** tab → **Report a vulnerability**).

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
