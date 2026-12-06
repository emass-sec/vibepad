# Self-hosting

VibePad runs on any Linux host with Docker, with the backend image in any OCI registry, any
domain and any Cloudflare account. This guide uses:

- **Backend:** one host (a small VM is plenty) running Postgres, the backend and `cloudflared` with
  `deploy/docker-compose.selfhost.yml`. The host needs no inbound ports: the backend listens on
  `127.0.0.1:8000` and a remotely managed Cloudflare Tunnel carries public traffic to it.
- **Frontend:** a Cloudflare Worker serving the built single-page app as static assets
  (`frontend/wrangler.jsonc`).

The examples use `api.example.com` for the API and `app.example.com` for the frontend; replace
them with your own. The two hosts must be on the same site (the same registrable domain), because
the session cookie is `SameSite=Lax`.

## 1. Build and publish the backend image

Either build it yourself:

```bash
docker build --platform linux/amd64 -t ghcr.io/<you>/vibepad-backend:v1.0.0 backend
docker push ghcr.io/<you>/vibepad-backend:v1.0.0
```

or let `release.yml` do it in your fork: set the repo variables `REGISTRY` (e.g. `ghcr.io`) and
`IMAGE_NAME` (e.g. `<you>/vibepad-backend`), and for registries other than GHCR the secrets
`REGISTRY_USERNAME` and `REGISTRY_PASSWORD`. Every `v*` tag then builds, tests and pushes
`<REGISTRY>/<IMAGE_NAME>:<tag>`. With the variables unset, releases build and test only.

### Optional: trigger your own deploy pipeline on release

`release.yml` can notify another repository (for example a private repo that deploys your
instance) after a release builds and passes its tests. It fires `repository_dispatch` there with
`event_type: release` and `client_payload: {"tag": "v1.2.3", "sha": "<commit>"}`. The job is
skipped unless you set:

| Name | Kind | Value |
| --- | --- | --- |
| `DISPATCH_REPO` | Actions variable | Target repo as `owner/repo` |
| `RELEASE_APP_CLIENT_ID` | Actions variable | Client ID of a GitHub App installed **only** on the target repo, with Repository permission **Contents: Read and write** (needed for dispatches) |
| `RELEASE_APP_PRIVATE_KEY` | Actions secret | That App's private key (`.pem`) |

The workflow mints a one-hour installation token scoped to the target repo with
`actions/create-github-app-token`; no long-lived personal token is involved. In the target repo,
listen with `on: repository_dispatch: types: [release]`, and treat the payload as untrusted input
(validate the tag format and check that the tag points at the given SHA).

Note the image **digest** (`docker buildx imagetools inspect <image>:<tag>`) and deploy by digest
(`<image>@sha256:...`), so a re-pushed tag can never change what runs.

## 2. Create the Cloudflare Tunnel

1. Add your domain to Cloudflare.
2. Zero Trust → Networks → Tunnels → **Create a tunnel** → Cloudflared. Copy the token from the
   install command (you won't install the connector by hand; the compose file runs it).
3. Add a **public hostname**: `api.example.com` → service `http://localhost:8000`.

Never run two connectors with the same token on different hosts: Cloudflare would split requests
between them, and with two databases your data would diverge.

## 3. Prepare the host

Install Docker Engine with the compose plugin. Recommended on a 1 GB VM: a 2 GB swap file
(password hashing uses 64 MiB per login) and a cap on journald and container log size. Allow no
inbound traffic except your own admin access (SSH from a restricted range, or your cloud's
identity-aware proxy).

```bash
sudo install -d -m 700 /opt/vibepad
sudo cp deploy/docker-compose.selfhost.yml /opt/vibepad/
sudo tee /opt/vibepad/.env >/dev/null <<'EOF'
BACKEND_IMAGE=ghcr.io/<you>/vibepad-backend@sha256:<digest>
CORS_ORIGINS=https://app.example.com
TUNNEL_TOKEN=<tunnel token>
POSTGRES_PASSWORD=<output of: openssl rand -hex 32>
SIGNUP_MODE=invite
EOF
sudo chmod 600 /opt/vibepad/.env
```

Keep `.env` out of version control. `POSTGRES_PASSWORD` is embedded in the database URL, so stick
to URL-safe characters.

Optional settings for password hashing (argon2 uses 64 MiB and a CPU core for each login, signup
or password reset):

| Variable | Default | Meaning |
| --- | --- | --- |
| `PASSWORD_HASH_CONCURRENCY` | `2` | At most this many hashes run at once; further logins wait for a free slot. Keep `concurrency × 64 MiB` well inside free RAM. On a 1 GB VM, 2 keeps a burst of logins out of swap. |
| `PASSWORD_HASH_TIMEOUT_SECONDS` | `30` | How long a request waits for a slot. After that it gets `503` with `Retry-After` instead of hashing. Keep it below your proxy's origin timeout (Cloudflare: 100 s). |

## 4. Start the stack

```bash
cd /opt/vibepad
alias dc='sudo docker compose --env-file .env -f docker-compose.selfhost.yml'
dc pull
dc up -d
curl -fsS http://localhost:8000/health          # on the host
curl -fsS https://api.example.com/health        # through the tunnel
```

The backend runs `alembic upgrade head` every time it starts, so the schema is created on the first
start and migrated on every upgrade.

## 5. Deploy the frontend

The API URL is baked into the bundle at **build** time:

```bash
cd frontend
npm ci
VITE_API_BASE_URL=https://api.example.com npm run build
grep -rq 'api.example.com' dist/assets && echo "API URL baked in"
```

Set your Worker name in `frontend/wrangler.jsonc`, attach `app.example.com` as a custom domain
(add `"routes": [{ "pattern": "app.example.com", "custom_domain": true }]` or use the dashboard),
then `npx wrangler deploy`. If `VITE_API_BASE_URL` is missing, the build still succeeds but the app
calls `http://localhost:8000` and nobody can log in.

## 6. First admin and invites

With `SIGNUP_MODE=invite` nobody can sign up until an admin creates an invite. For the first
account, either sign up with `SIGNUP_MODE=open` and switch back to `invite` (then `dc up -d`), or
create the user any way you like. Then grant admin from the host (there is no API or UI for it, by
design):

```bash
dc exec -T backend python -m app.cli make-admin USERNAME
```

Create invites at `https://app.example.com/admin` and share
`https://app.example.com/signup?invite=CODE`.

## Resetting a user's password

`set-password` prompts twice and refuses to run without a terminal, so the password is never echoed
or passed as an argument. From an interactive shell on the host:

```bash
sudo docker exec -it vibepad-backend-1 python -m app.cli set-password USERNAME
```

(confirm the container name with `sudo docker ps --format '{{.Names}}'`). It applies the signup
rules (6-128 characters), hashes with argon2id and signs that user out everywhere.

## Upgrading

Point `BACKEND_IMAGE` at the new digest, then `dc pull && dc up -d`. Migrations run on start.

Roll back only to a version with **no newer migrations**: migrations are never reverted, and an
older image can't start against a database at a newer revision. Otherwise roll forward with a fix.

## Rotating the database password

Postgres reads `POSTGRES_PASSWORD` only when it first initializes the volume. Change it inside
Postgres first, then in `.env`, then restart:

```bash
dc exec db psql -U notes -c "ALTER USER notes PASSWORD '<new>'"
# edit POSTGRES_PASSWORD in .env
dc up -d
```

## Postgres major-version upgrades

A major bump (e.g. `postgres:18-alpine` → `19-alpine`) is **not** a tag change: the official
images refuse to start on data from an older major, so a bare bump would crash-loop the database.
Use a dump/restore into a **new** volume:

1. Back up (`dc exec -T db pg_dump -U notes -d notes -Fc > notes.dump`, plus a disk snapshot if
   your host supports it) and stop writes (`dc stop backend`).
2. Record row counts per table as a before/after check.
3. Change the image and give the db service a new volume name (e.g. `pgdata19`), start only `db`,
   restore with `pg_restore -U notes -d notes --no-owner --single-transaction --exit-on-error`,
   and compare the row counts.
4. Start the stack. The old volume stays untouched as your rollback copy until you're satisfied.

## Backups

Nothing is backed up automatically. At minimum, run a nightly `pg_dump -Fc` to off-host storage
and test restoring it.
