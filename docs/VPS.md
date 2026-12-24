# Tracebase on a VPS

One Ubuntu 24.04 server with Docker runs the whole product: Postgres 17, the API (with
its job-queue worker), the web app, and a Caddy proxy that gets certificates from Let's
Encrypt. Conduit can share the same server and the same Caddy. Everything lives in
`deploy/vps/`; this page takes you from a fresh server to a signed-in user, then covers
running it.

```
                         ┌──────────────── one VPS ────────────────────────────────────┐
 browser ──https──► Caddy (/srv/edge, ports 80/443) ── network "edge" ──┐               │
 CI (API token) ─https─►  │                                            │               │
                          │   tracebase.example.com ─► tracebase-web:3002 (Next.js)     │
                          │   api.tracebase.example.com ─► tracebase-api:8000 (FastAPI) │
                          │   conduit.example.com ─► Conduit's stack (its docs/VPS.md)  │
                          │                                                             │
                          │   tracebase-web ──JWT──► tracebase-api ──► tracebase-db     │
                          │   (private network "tracebase_private", no published ports) │
                          └─────────────────────────────────────────────────────────────┘
```

- **The browser only talks to the web host.** Server components and actions call the API
  over the private network; live run progress (SSE) is proxied by the web server.
- **The API has its own host** because API tokens call it directly: CI release gates
  (docs/CI-GATE.md) and scripts. The web app shows this URL in Settings → API tokens.
- **Only Caddy publishes ports.** Postgres, the API and the web app have none.
- **Models cost the operator nothing.** The offline `fake:*` models work with no key; real
  models run on keys users enter in Settings (BYOK), sealed with `TRACEBASE_SECRETS_KEY`.
  Vertex AI stays off.

| File | What |
| --- | --- |
| `deploy/vps/compose.yml` | The stack, project `tracebase`: `db`, one-shot `migrate` and `auth-migrate`, `tracebase-api`, `tracebase-web`, optional `tracebase-worker` |
| `deploy/vps/.env.example` | Every setting, commented. `init-env.sh` turns it into `.env` |
| `deploy/vps/init-env.sh` | Writes `.env` (mode 600) with generated secrets |
| `deploy/vps/deploy.sh` | Pull or build, migrate, start, wait for health, install the Caddy site |
| `deploy/vps/edge.sh`, `deploy/vps/edge/` | The shared Caddy stack (identical in the Conduit repo) |
| `deploy/vps/tracebase.caddy.tmpl` | Tracebase's Caddy sites, rendered from `.env` |
| `deploy/vps/backup.sh`, `restore.sh`, `tracebase-backup.{service,timer}` | Nightly `pg_dump`, 14 kept, optional off-site copy |
| `.github/workflows/release.yml` | Builds and pushes the images to GHCR on `main` and `v*` tags |

## 1. Provision the server

Any provider. Ubuntu 24.04 LTS, x86-64 (the published images are `linux/amd64`; on an
Arm server build them there with `deploy.sh --build`). For Tracebase alone 2 vCPU and
2 GB RAM is enough; with Conduit on the same box take **2 vCPU, 4 GB, 40 GB disk**
(see [Sizing](#sizing)). Add your SSH key at creation, then:

```bash
ssh root@<server-ip>
adduser --disabled-password --gecos "" deploy
usermod -aG sudo deploy
mkdir -p /home/deploy/.ssh && cp ~/.ssh/authorized_keys /home/deploy/.ssh/
chown -R deploy:deploy /home/deploy/.ssh && chmod 700 /home/deploy/.ssh
passwd deploy                                  # for sudo
# Key-only SSH, no root login:
sed -i 's/^#\?PasswordAuthentication .*/PasswordAuthentication no/; s/^#\?PermitRootLogin .*/PermitRootLogin no/' /etc/ssh/sshd_config
systemctl restart ssh
apt-get update && apt-get -y upgrade && apt-get -y install unattended-upgrades git curl
```

Log in again as `deploy` for everything below.

## 2. DNS

Create these records at your DNS provider, pointing at the server's IPv4 (A) and, if it
has one, IPv6 (AAAA):

| Name | Type | Value |
| --- | --- | --- |
| `tracebase.example.com` | A / AAAA | server IP |
| `api.tracebase.example.com` | A / AAAA | server IP |
| `conduit.example.com` (and its gateway host) | A / AAAA | server IP, if Conduit shares the box |

Caddy can only get a certificate once the name resolves to this server and port 80 is
reachable. Check with `dig +short tracebase.example.com`. Behind Cloudflare, start with
the proxy off (grey cloud) so Let's Encrypt can reach Caddy; see Troubleshooting.

## 3. Firewall

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 443/udp        # HTTP/3
sudo ufw enable
sudo ufw status verbose
```

Docker writes its own iptables rules and bypasses ufw for **published** ports. That's why
nothing but Caddy publishes one: Postgres, the API and the web app are reachable only on
Docker networks. Don't add `ports:` to `deploy/vps/compose.yml`.

## 4. Docker

Docker Engine and the compose plugin from Docker's apt repository (not the `docker.io`
snap or package):

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update
sudo apt-get -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker deploy && newgrp docker
docker compose version
```

## 5. Clone into /srv/apps

```bash
sudo install -d -o deploy -g deploy /srv/apps /srv/edge /srv/backups
cd /srv/apps
git clone https://github.com/samanx10/tracebase.git
cd tracebase
```

A private repository needs a deploy key (`ssh-keygen -t ed25519`, add the public key
under the repo's Settings → Deploy keys, read-only) and the `git@github.com:` URL.

## 6. The shared edge proxy

```bash
deploy/vps/edge.sh install --email you@example.com
```

It copies `deploy/vps/edge/compose.yml` and `Caddyfile` to `/srv/edge` (only if they
aren't there yet: Conduit's copy is identical, whichever repo installs first), writes
`/srv/edge/.env` with `ACME_EMAIL`, creates the docker network `edge` if missing, and
starts `caddy:2.10-alpine`. The Caddyfile imports every `/srv/edge/sites/*.caddy`; each
product installs its own site file there with `edge.sh site`. `edge.sh status` lists the
containers on `edge`; `edge.sh logs` follows Caddy's log.

## 7. Configure

```bash
deploy/vps/init-env.sh --web-host tracebase.example.com --api-host api.tracebase.example.com \
  --email you@example.com
```

Without flags it asks. It writes `deploy/vps/.env` with mode 600 and fresh
`POSTGRES_PASSWORD`, `BETTER_AUTH_SECRET` and `TRACEBASE_SECRETS_KEY`, and refuses to
overwrite an existing one unless `--force` (which keeps the old file as `.env.bak-<time>`).
Every setting is explained in `deploy/vps/.env.example`.

Then:

1. **Save a copy of `.env` offline** (a password manager). `TRACEBASE_SECRETS_KEY` seals
   every stored model key, Conduit secret and webhook secret; a database backup without it
   restores rows nobody can unseal.
2. **Set email**: `RESEND_API_KEY` and `EMAIL_FROM` ([Email](#email)). Without them the
   demo and OAuth work, email sign-up doesn't.
3. Optional: Google / GitHub sign-in ([OAuth](#oauth-callback-urls)), `SITE_GITHUB_URL`,
   `SITE_CONTACT`.

## 8. Deploy

```bash
deploy/vps/deploy.sh                 # pull the published images
deploy/vps/deploy.sh --build         # or build them on this server from the checkout
```

What it does, in order (safe to re-run any time):

1. Checks `.env`: required values present, mode 600, no example hosts, and refuses
   `EMAIL_LOG_ONLY=1` on a public host.
2. Makes sure the edge proxy runs (installs it if not).
3. Pulls `${IMAGE_REGISTRY}/tracebase-{api,web,auth-migrate}:${IMAGE_TAG}` and
   `postgres:17-alpine`, or builds them.
4. `docker compose up -d --wait`: Postgres becomes healthy, `migrate` (`python -m
   app.migrate`) and `auth-migrate` (`pnpm auth:migrate`) run to completion, the web app
   starts and the API starts after it. The API refuses to start with pending migrations,
   so a failed migration stops here, with its log printed. `--wait` returns once the API's
   `/readyz` and the web app's `/login` answer.
5. Renders `deploy/vps/tracebase.caddy.tmpl` (both hosts, security headers, zstd/gzip
   except for event streams, `flush_interval -1` so SSE isn't buffered) and installs it
   with `edge.sh site tracebase`. Caddy validates it on reload; a rejected site is rolled
   back and the other sites keep serving.
6. Checks `https://<web>/login` and `https://<api>/readyz` through Caddy (the first
   certificates take a few seconds), records the deploy in `deploy/vps/.deploy-history`
   and prints the URLs.

Images from GHCR are public when the repository is public. For a private one, log in once
with a token that has `read:packages`: `echo <token> | docker login ghcr.io -u <user> --password-stdin`.

## 9. First sign-in

Open `https://tracebase.example.com`:

- **Continue as demo** (or `/demo`) needs nothing configured: a throwaway workspace with
  the sample agent on the offline `fake:triage` model. Run it from Overview.
- **Sign up with email** sends a confirmation link through Resend. The first account
  creates its own project and owns it; invite the rest in Settings → Members.
- **Model keys**: Settings → Model keys. Users paste their own Anthropic, OpenAI,
  Gemini or OpenAI-compatible keys; the server seals them with `TRACEBASE_SECRETS_KEY`.
- **CI**: Settings → API tokens shows `https://api.tracebase.example.com` in the example
  command (docs/CI-GATE.md).

## Email

Account email (address confirmation, password reset, invitations) goes through
[Resend](https://resend.com): add and verify a domain you own (SPF and DKIM records at
your DNS provider), create an API key, then in `deploy/vps/.env`:

```
RESEND_API_KEY=re_...
EMAIL_FROM=Tracebase <auth@example.com>
```

and `deploy/vps/deploy.sh`. The free tier sends 3,000 emails a month.

In production the web app throws instead of pretending to send when Resend isn't
configured, so a sign-up never silently waits for a link that will never come.
`EMAIL_LOG_ONLY=1` prints the links to `docker compose -f deploy/vps/compose.yml logs tracebase-web` instead; it exists for
local smoke tests on `*.localhost`, and **`deploy.sh` and the web app refuse it on a public host**:
the confirmation link is what proves a person owns the address. With the links in a log
instead of the inbox, nobody real receives them, and whoever can read the log can confirm
an account in anyone's name.

## OAuth callback URLs

Optional. Each provider's button appears once both its values are set in `.env`.

| Provider | Where | Register |
| --- | --- | --- |
| Google | console.cloud.google.com → APIs & Services → Credentials → OAuth client (Web) | Authorized redirect URI `https://tracebase.example.com/api/auth/callback/google` |
| GitHub | github.com/settings/developers → New OAuth App | Authorization callback URL `https://tracebase.example.com/api/auth/callback/github` |

Then set `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` or `GITHUB_CLIENT_ID` /
`GITHUB_CLIENT_SECRET` and redeploy. A mismatch is the classic `redirect_uri_mismatch`.
GitHub allows one callback per OAuth app, so use a separate app per environment.

## Conduit on the same box

Both products follow the same layout, so one server holds both:

```
/srv/edge                    Caddy (shared): compose.yml, Caddyfile, .env, sites/
/srv/edge/sites/tracebase.caddy, /srv/edge/sites/conduit.caddy
/srv/apps/tracebase          this repo; stack "tracebase"
/srv/apps/conduit            Conduit's repo; stack "conduit" (its docs/VPS.md)
/srv/backups/{tracebase,conduit}
```

Whichever is installed first runs `edge.sh install`; the second finds it running and
only adds its site. Each stack keeps its own database and private network and joins
`edge` only with the services Caddy must reach, under names no other stack uses
(`tracebase-web`, `tracebase-api`; Conduit's `conduit-web`, `conduit-gateway`): every name
on `edge` is visible to both stacks.

**Connecting Tracebase to Conduit (default: the public URL).** In Conduit, Agents →
"Tracebase" preset → Copy connection string, then in Tracebase, Settings → Conduit, paste
it and Save (it tests the connection first). The connection string carries Conduit's
public `https://` gateway URL, so the call leaves through Caddy and comes back in; it
works the same whether Conduit is on this box or another. Nothing to configure.

**Run links for approvers.** Every call to Conduit carries a link to the run that made it
(`_meta.trace_url`), which Conduit shows its approvers. compose sets
`TRACEBASE_WEB_URL=https://<TRACEBASE_WEB_HOST>`, so these links work out of the box.

**Internal alternative.** To keep calls on the box, use Conduit's gateway over the
shared `edge` network instead: Conduit's stack gives its gateway the alias
`conduit-gateway` (port 8001). Set `CONDUIT_URL_ALLOW_PRIVATE=true` in `.env`,
redeploy, and in Settings → Conduit enter the gateway URL `http://conduit-gateway:8001`
(replace the URL from the pasted connection string). The flag lets every project on this
Tracebase connect to private addresses, so use it only when you trust every project
admin. Plain http is fine here: the traffic never leaves the Docker network.

## Backups

`deploy/vps/backup.sh` dumps the database with `pg_dump --format=custom`, checks the dump
reads back, writes it to `BACKUP_DIR` (`/srv/backups/tracebase`, mode 600), keeps the
newest `BACKUP_KEEP` (14) and, if set, copies it off the machine:

- `BACKUP_RCLONE_REMOTE=b2:my-bucket/tracebase` (any rclone remote; `rclone config` first), or
- `BACKUP_S3_URI=s3://my-bucket/tracebase` (the aws CLI, configured for the `deploy` user).

Off-site copies aren't pruned by the script: set a lifecycle rule on the bucket.

Nightly at 03:15 with systemd:

```bash
sudo cp deploy/vps/tracebase-backup.service deploy/vps/tracebase-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tracebase-backup.timer
systemctl list-timers tracebase-backup.timer
sudo systemctl start tracebase-backup.service && journalctl -u tracebase-backup.service -n 20
```

The unit runs as `deploy` from `/srv/apps/tracebase`; change `User=` and the paths with
`sudo systemctl edit tracebase-backup.service` if yours differ.

**Restore:**

```bash
deploy/vps/backup.sh --list
deploy/vps/restore.sh latest            # or a path; asks you to type "restore"
```

It stops the API and web app, dumps the current database to `pre-restore-<time>.dump`
first, restores into a scratch database (a failed restore leaves the live one untouched),
swaps it in, and starts the stack again; migrations bring an older dump up to date. Use
the `.env` that was live when the dump was made. Test a restore now and then: a backup
you have never restored is a hope.

## Upgrades and rollback

```bash
cd /srv/apps/tracebase && git pull      # scripts, compose and docs
deploy/vps/backup.sh                    # before any release with migrations
deploy/vps/deploy.sh                    # IMAGE_TAG from .env (latest by default)
IMAGE_TAG=v1.4.0 deploy/vps/deploy.sh   # or a given release
```

`release.yml` tags each image `sha-<commit>`, `latest` (main) and, for a `v1.4.0` tag,
`1.4.0`, `1.4` and `v1.4.0`. Pin `IMAGE_TAG` in `.env` to a version or a sha to stop
following `latest`. `deploy/vps/.deploy-history` records each deploy's tag.

**Rollback.** Deploy the previous tag:

```bash
tail deploy/vps/.deploy-history
IMAGE_TAG=sha-1a2b3c4 deploy/vps/deploy.sh
```

Migrations only go forward. Releases add columns and tables rather than renaming in place,
so the previous images normally run on the newer schema. If a release's notes say a
migration isn't backward compatible, roll back by restoring the backup you took before
upgrading (`restore.sh`), then deploying the old tag.

To build an unreleased commit on the server: `git checkout <sha> && deploy/vps/deploy.sh --build`.

## Health and logs

```bash
cd /srv/apps/tracebase
docker compose -f deploy/vps/compose.yml ps                 # state and health of each service
docker compose -f deploy/vps/compose.yml logs -f tracebase-api tracebase-web   # JSON lines, request_id, run_id
curl -s https://api.tracebase.example.com/readyz | jq       # database, migrations, listener, worker, queue
deploy/vps/edge.sh logs                                     # Caddy: requests, certificates
docker stats --no-stream                                    # memory against the limits
```

`/readyz` answers 503 with the failing check when anything is wrong; point an uptime
monitor (UptimeRobot, Better Stack, Healthchecks) at it and at `https://<web>/login`.
Logs rotate at 10 MB × 5 files per container. Every container restarts on its own
(`unless-stopped`) and comes back after a reboot.

**The worker.** The queue worker runs inside the API process, and `/readyz` reports it.
To scale or restart it separately, set `COMPOSE_PROFILES=worker` and
`API_WORKER_ENABLED=false` in `.env` and redeploy: a `tracebase-worker` container then runs
`python -m app.worker`. Switching back removes it. Runs are durable either way (leases and checkpoints, ADR-002): a
worker killed mid-run is resumed by the next one.

## Sizing

Default memory limits (in `.env`) are set for a 4 GB box shared with Conduit:

| Service | Limit | Typical |
| --- | --- | --- |
| `db` (Postgres 17) | `DB_MEM_LIMIT=768m` | 100–300 MB |
| `tracebase-api` (with worker) | `API_MEM_LIMIT=768m` | 150–300 MB |
| `tracebase-web` | `WEB_MEM_LIMIT=512m` | 120–250 MB |
| `tracebase-worker` (optional) | `WORKER_MEM_LIMIT=512m` | 100–200 MB |
| `auth-migrate` (one-shot) | 768 MB | during deploys only |
| Caddy (shared) | none | 30–60 MB |

Tracebase alone fits in 2 GB; with Conduit, 4 GB leaves room for builds. Building images on
the server (`--build`) needs about 2 GB free for the Next.js build; pulling doesn't. Add
swap on small boxes (`sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo
mkswap /swapfile && sudo swapon /swapfile`, plus a line in `/etc/fstab`). Model calls run
on the users' providers, so CPU is mostly JSON, SQL and SSE; raise `WORKER_CONCURRENCY`
(4) before adding cores. Disk grows with traces: set `RUN_RETENTION_DAYS` (below) to cap it.

Extra API settings that `compose.yml` doesn't pass (`RUN_RETENTION_DAYS`,
`PROJECT_MAX_RUNNING`, `RUN_RATE_PER_MINUTE`, ...; docs/DEPLOYMENT.md, "API
environment") go in a git-ignored `deploy/vps/compose.override.yml`, which the scripts
load when present:

```yaml
services:
  tracebase-api:
    environment:
      RUN_RETENTION_DAYS: "90"
```

## Vercel

The VPS web app replaces the Vercel deployment: one web app per database, or users and
sessions split in two. To retire Vercel:

1. Point the web host's DNS at the VPS (step 2) and deploy.
2. In Vercel: Project → Settings → Git → **Disconnect** the repository (or delete the
   project), and remove the domain under Settings → Domains.
3. Optional: set `"main": false` under `git.deploymentEnabled` in `web/vercel.json` so a
   reconnected project still never builds.

The Cloud Run scripts in `deploy/gcp/` are unaffected and independent of this.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Browser shows a certificate error, Caddy logs `challenge failed` | DNS doesn't point here yet, port 80 is blocked (`ufw status`, the provider's firewall), or Cloudflare's proxy is on. Fix it, then `deploy/vps/edge.sh reload`. Let's Encrypt rate-limits repeated failures for an hour |
| Behind Cloudflare (orange cloud) | SSL mode **Full (strict)**, and set `AUTH_IP_HEADERS=cf-connecting-ip` so sign-in limits see the real client, not Cloudflare |
| `deploy.sh` stops with `migrate` or `auth-migrate` exited 1 | The migration's log is printed. Nothing new started; the old containers keep serving if they were up. Fix, then re-run (both migrations are idempotent) |
| `tracebase-api` unhealthy | `curl -s https://<api>/readyz` (or `docker compose -f deploy/vps/compose.yml logs tracebase-api`) names the failing check: `database`, `pending_migrations`, `listener`, `worker` |
| Web app starts, then exits with `AUTH_IP_HEADERS is not set` or `BETTER_AUTH_SECRET is a placeholder` | `.env` was edited by hand: keep `AUTH_IP_HEADERS=x-forwarded-for` and a real secret (`init-env.sh` makes one) |
| `502` from Caddy | The container is down or not on `edge`: `docker network inspect edge` should list `tracebase-tracebase-web-1` and `tracebase-tracebase-api-1`; re-run `deploy.sh` |
| Live run progress only appears on refresh | Something buffers the event stream: a CDN or a proxy in front of Caddy. Caddy's own config flushes it (`flush_interval -1`, no compression for `text/event-stream`) |
| Every app page says the API isn't reachable | `tracebase-api` is down or unhealthy: see above |
| API answers 401 for every call | `TRACEBASE_WEB_HOST` changed without a redeploy of both services: `deploy.sh` (tokens carry the web origin as `iss`) |
| Sign-up says email isn't configured | Set `RESEND_API_KEY` and `EMAIL_FROM`, redeploy |
| Stored model keys show as unreadable | `TRACEBASE_SECRETS_KEY` changed. Put the old value back from your offline copy of `.env` |
| `pull access denied` for `ghcr.io/...` | Private packages: `docker login ghcr.io`, or `deploy.sh --build` |
| Runs stay `queued` | The worker is off: `API_WORKER_ENABLED=false` without `COMPOSE_PROFILES=worker`. `/readyz` shows `"worker": "disabled"` |
| Conduit connection test fails with a private-address error | Using `http://conduit-gateway:8001` needs `CONDUIT_URL_ALLOW_PRIVATE=true` and a redeploy; or use Conduit's public URL |
| Out of memory during `--build` | Add swap (Sizing), or pull the published images instead |

## Checking these files

```bash
# ci-check
bash -n deploy/vps/lib.sh deploy/vps/edge.sh deploy/vps/init-env.sh deploy/vps/deploy.sh \
  deploy/vps/backup.sh deploy/vps/restore.sh
grep -q 'import /etc/caddy/sites/\*.caddy' deploy/vps/edge/Caddyfile
grep -q '__TRACEBASE_WEB_HOST__' deploy/vps/tracebase.caddy.tmpl
grep -q '^TRACEBASE_SECRETS_KEY=$' deploy/vps/.env.example
```
