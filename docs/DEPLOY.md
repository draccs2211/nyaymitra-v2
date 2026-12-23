# Deploying NyayMitra (pilot: 1–5 firms on one server)

Everything runs with Docker Compose on one Linux server. Nothing here is tied to a cloud provider.

```text
browser ──HTTPS──► web (Caddy: certificate, security headers, the frontend, /api proxy)
                     └──► api (FastAPI, 1 worker) ──► db (PostgreSQL 16)
                                                └──► redis (cache, rate limits; optional)
scheduler: daily retention purge          backup: daily encrypted backups into ./backups
```

Only ports 80 and 443 are public. The API, database and Redis are reachable only inside the stack.

## 1. Server

- Ubuntu 24.04 LTS (any Linux with Docker works). Docker Engine with the Compose plugin.
- 2 vCPU, 4 GB RAM, 40 GB disk is a sensible start for a pilot. The API keeps the embedding model in
  memory; check `docker stats` after a week of use.
- A region in India if the firms ask for it (the OpenAI calls still leave the country; the privacy
  policy says so).
- Firewall: allow 22 (SSH, preferably keys only), 80 and 443; block everything else.
- Turn on the provider's disk encryption if it has one (the privacy draft asks you to confirm this).

## 2. Domain

Create an `A` record (and `AAAA` for IPv6) for the app's name, e.g. `app.example.in`, pointing at
the server. Caddy requests the Let's Encrypt certificate on first start, so DNS must already resolve
and ports 80/443 must be open.

## 3. Secrets: `.env`

```bash
git clone <repo> nyaymitra && cd nyaymitra
cp .env.example .env && chmod 600 .env
```

Fill in (generate each value fresh; never reuse development values):

| Variable | How to make it |
| --- | --- |
| `APP_ENV=production` | |
| `SITE_ADDRESS` | the domain from step 2 |
| `SECRET_KEY` | `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `POSTGRES_PASSWORD` | `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `FILE_ENCRYPTION_KEY` | `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` (or `docker run --rm nyaymitra-api python -c ...` after the build) |
| `BACKUP_PASSPHRASE` | `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `OPENAI_API_KEY` | a key for this deployment, with a monthly spend limit set at OpenAI |
| `COHERE_API_KEY`, `INDIAN_KANOON_API_KEY` | optional (production Cohere key, not the trial key) |

Leave `DATABASE_URL` and `REDIS_URL` as they are: Compose sets them for the containers.

**Keep a copy of `.env` off the server** (e.g. a password manager). Without `FILE_ENCRYPTION_KEY`
the uploaded case files cannot be read, and without `BACKUP_PASSPHRASE` the backups cannot be
restored. Losing the server must not mean losing these.

## 4. First start

```bash
docker compose up -d --build                       # first build takes 15-20 minutes (CPU torch, models)
docker compose exec api python -m backend.data_loader          # load the legal corpus
docker compose restart api                                       # the API reads the keyword index at start
docker compose exec api python -m backend.maintenance preflight
```

The API needs a few minutes after start (migrations, model warm-up) before `/health` answers.
`data_loader` runs inside the api container and took ~15 minutes on a laptop: do not stop or
restart the api while it runs (that kills the loader and leaves the corpus empty; `preflight`
then reports it).

`preflight` lists every setting and service as OK / WARN / ERROR. Fix every ERROR before anyone
signs in; read each WARN (e.g. no Indian Kanoon key = no case-law discovery).

Then, from your own computer:

```bash
python -m scripts.smoke_check https://app.example.in
```

It checks the HTTPS redirect and certificate, security headers, the app and its routes, `/health`,
that the API requires login and that `/ready` and the API docs are not public. All must pass.

Onboard the first firm:

```bash
docker compose exec api python -m backend.maintenance create-firm --name "Firm Name" --admin-email admin@firm.in
```

It prints a one-time invite code. Send it to the firm's admin over a private channel; they open
`https://app.example.in/invite`, register with it, and invite their colleagues from the Firm page.

## 5. Backups

The `backup` service runs at start and then every 24 hours:

- `backups/db-<time>.dump.enc`: the whole database (`pg_dump`), and
- `backups/uploads-<time>.tar.gz.enc`: the uploaded case files (already encrypted with
  `FILE_ENCRYPTION_KEY`),

both encrypted with `BACKUP_PASSPHRASE` (AES-256, openssl PBKDF2). Each backup is decrypted and read back
before it is kept. Backups older than `BACKUP_KEEP_DAYS` (14, as the privacy policy says) are deleted.
The search index (`chroma` volume) is not backed up: `data_loader` rebuilds it.

`./backups` on the same server is not enough: **copy it to another place every day** (another
provider's object storage or a second machine, e.g. with `rclone` or `rsync` from a cron job), and
delete copies older than 14 days there too, so the privacy policy stays true.

Check the log: `docker compose logs --since 25h backup` shows `backup <time> OK` once a day.
Backup now (e.g. before an update): `docker compose exec backup backup.sh`.

### Restore (also as a drill, once before go-live and then every few months)

```bash
docker compose stop api scheduler
docker compose run --rm backup restore.sh latest       # or a stamp, e.g. 20261206T020000Z
docker compose start api scheduler
docker compose exec api python -m backend.maintenance preflight
```

`restore.sh` checks that both files decrypt before changing anything, replaces the database in one
transaction (an error leaves the current database as it was) and then replaces the case files.
For a drill, restore on a second server, not on the live one.

## 6. Updates

```bash
docker compose exec backup backup.sh             # fresh backup first
git pull
docker compose up -d --build                      # the api container runs `alembic upgrade head` on start
docker compose exec api python -m backend.maintenance preflight
python -m scripts.smoke_check https://app.example.in    # from your computer
```

If the legal corpus changed (`data/legal_corpus/`), also run
`docker compose exec api python -m backend.data_loader` and then `docker compose restart api`
(the running API keeps the keyword (BM25) index it loaded at start).

Rolling back: check out the previous commit and `docker compose up -d --build`. If the update
included a database migration, restore the backup taken before the update (section 5): an older
version of the code does not run on a newer schema.

Drafts awaiting review survive restarts (`CHECKPOINTER=postgres`). Questions running during a restart
fail and must be asked again; update outside office hours.

### Moving to another server

For example from a trial server to an Always Free ARM one. The data moves as one backup; the search
index is rebuilt. Users see a short outage (from step 1 until DNS points at the new server).

1. **New server:** sections 1 and 4's first command only. Use the same commit as the old server
   (`git checkout <commit>`) and the **old server's `.env`**, unchanged: the backups need
   `BACKUP_PASSPHRASE`, the case files `FILE_ENCRYPTION_KEY`, and the same `SECRET_KEY` keeps users
   signed in. On Oracle Cloud open 80 and 443 in the subnet's security list and in the server's own
   firewall (`iptables`), as for the first server. The first build on a 1-CPU ARM server is slower
   than on a laptop. Then `docker compose stop api scheduler`.
2. **Old server, final backup** (no one can write after it):
   ```bash
   docker compose stop api scheduler
   docker compose exec backup backup.sh                 # prints: backup <stamp> OK
   sudo chown "$USER" backups/*-<stamp>.*              # the backup files are root's, mode 600
   ```
3. **Copy both files of that stamp** to the new server's `nyaymitra/backups/` (e.g. `scp` to your
   computer, then to the new server). They are encrypted; keep them off shared folders anyway.
4. **New server, restore that stamp by name, not `latest`:** the backup service made a backup of the
   new, empty database when it started, and `latest` would restore that one.
   ```bash
   docker compose run --rm backup restore.sh <stamp>
   docker compose start api scheduler
   docker compose exec api python -m backend.data_loader     # search index (~15 min; not in backups)
   docker compose restart api
   docker compose exec api python -m backend.maintenance preflight
   ```
5. **DNS:** point the domain at the new server's IP (DuckDNS: update the IP on duckdns.org). Caddy gets
   the certificate once the name resolves to the new server. Then `smoke_check` from your computer,
   sign in and open a case with files.
6. Keep the old server (stopped) until the new one has run for a few days, then delete it.

## 7. Monitoring

- **Uptime:** point an external uptime monitor at `https://app.example.in/health` (any service;
  alerts by email/SMS go to you). `/ready` (database, corpus, OpenAI key, schema) is internal:
  `docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/ready').read().decode())"`.
- **Containers:** `docker compose ps` (the api shows `healthy`).
- **Logs:** `docker compose logs --since 1h api` (JSON lines with `X-Request-ID`; client text is not
  logged). Daily: `purge` counts in `docker compose logs scheduler`, `backup ... OK` in the backup log.
  Container logs rotate at 5 × 10 MB per service.
- **Disk:** `df -h` and `du -sh backups`; uploads grow with case files.
- **Cost:** each firm is capped at `DAILY_TOKEN_BUDGET` tokens a day; the Firm page shows today's use.
  Also set a monthly limit in the OpenAI dashboard.

## 8. Incidents

| What happened | Do this |
| --- | --- |
| A user's password or device is lost | The firm admin deactivates the user on the Firm page (signs them out everywhere). A user can also sign out everywhere themselves (`POST /api/auth/logout-all`). |
| `SECRET_KEY` may have leaked | Put a new one in `.env`, `docker compose up -d api`: every session ends and everyone signs in again. |
| `OPENAI_API_KEY` leaked | Revoke it at OpenAI, put the new key in `.env`, `docker compose up -d api`. |
| `FILE_ENCRYPTION_KEY` leaked | Put a new key first and the old one after a comma (`new,old`) and restart; new files use the new key, older files stay readable with the old one. Keep the old key until those files are deleted. |
| Server lost | New server (sections 1-4 with the saved `.env`), copy the latest backups into `./backups`, restore them by their stamp, not `latest` (see "Moving to another server"), point DNS at the new server. |
| Personal-data breach | As the privacy policy (section 7) promises: inform the affected firms without delay and help them notify the Data Protection Board of India and the people affected. The lawyer reviewing the policy should confirm these steps before go-live. |

## 9. Before the first real client

- [ ] Lawyer review of the legal content and the IPC→BNS table (see `CLAUDE.md`, known issue 1).
- [ ] Privacy Policy and Terms: placeholders filled and reviewed (`/privacy`, `/terms`).
- [ ] Agreements with the firms, and OpenAI/Cohere API terms checked.
- [ ] `preflight`: no errors. `smoke_check`: all pass.
- [ ] Restore drill done; backups copied off the server; `.env` saved off the server.
- [ ] Uptime monitor and OpenAI spend limit set.
