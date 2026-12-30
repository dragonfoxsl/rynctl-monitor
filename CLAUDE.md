# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

A self-hosted web UI for managing, scheduling, and monitoring rsync jobs on Linux servers. Full-stack app with Python FastAPI backend + Preact SPA frontend, running in Docker with SQLite persistence. Pairs with [rynctl.com](https://rynctl.com) (the command generator).

## Commands

### Docker (recommended)

```bash
docker compose up -d                # start app
docker compose down                 # stop
make up                             # start app (rynctl-monitor service only)
make down                           # stop
make build                          # build container
make frontend-build                 # build frontend in container
make backend-tests                  # run backend tests in container
make e2e-tests                      # run e2e tests in container
make verify                         # frontend-build + backend-tests + e2e-tests
```

### Local development (no Docker)

```bash
# Backend
pip install -r requirements.txt
python run.py                       # starts on localhost:8080

# Frontend
cd frontend
npm install
npm run build                       # outputs to static/dist/

# Tests
pip install -r requirements-dev.txt
pytest
```

## Tech Stack

- **Backend**: Python 3.12, FastAPI, Uvicorn, APScheduler, SQLite (WAL mode)
- **Frontend**: Preact 10.29 + Preact Signals, Vite 8, hash-based routing
- **Container**: Docker multi-stage (Node 24 build → Python 3.12-slim prod), amd64 + arm64
- **CI**: GitHub Actions → GHCR (`ghcr.io/dragonfoxsl/rynctl-monitor`)

## Architecture

### Backend (`backend/`)

| File | Purpose |
|------|---------|
| `app.py` | FastAPI app, lifespan (init DB → recover jobs → start scheduler), CompressedStaticFiles, SPA catch-all |
| `config.py` | Env vars + `.env` file loading (singleton) |
| `database.py` | SQLite connection (WAL, foreign keys), schema init, ALTER TABLE migrations, admin seeding |
| `schema.sql` | DDL: users, sessions, jobs, job_runs, pending_retries, audit_log, app_state (with CASCADE deletes) |
| `security.py` | PBKDF2-SHA256 (100k iterations), 64-char hex session tokens, CSRF tokens, role checks |
| `middleware.py` | SecurityHeadersMiddleware, RateLimitMiddleware (sliding window per session, per IP for login and visitors), CSRFMiddleware, RequestLoggingMiddleware |
| `rsync.py` | `build_rsync_command()`, `parse_rsync_stats()`, `run_rsync_job()` (subprocess + timeout + retry) |
| `ssh.py` | Shared `ssh_options()` for jobs, SSH test, and remote browse; host keys kept in `{DATA_DIR}/known_hosts` |
| `job_runner.py` | Thread-safe queue + `RYNCTL_MAX_CONCURRENT_JOBS` worker threads, `enqueue_job()`, `stop_job()`, prevents duplicate/concurrent runs |
| `scheduler.py` | APScheduler cron triggers, `schedule_job()`, `load_schedules()` and `catch_up_schedules()` on startup, `last_alive` heartbeat |
| `models.py` | Pydantic request models (LoginRequest, JobPayload, SSHTestRequest, BrowseRequest, etc.) |
| `metrics.py` | Prometheus-compatible exporter (counters, gauges, histograms, thread-safe) |
| `notifications.py` | Alerts to a JSON webhook, Slack, Discord, Telegram, and email; `notify_run()`, `notify_stale()`, `send_test()` |
| `stale.py` | Jobs past their "no successful run" limit, and the hourly alert about them |
| `auto_backup.py` | Daily database copies in `BACKUP_DIR`, pruned to `RYNCTL_BACKUP_KEEP` |
| `validation.py` | Cron validation (via APScheduler), path normalization against BROWSE_ROOTS whitelist |
| `time_utils.py` | UTC datetime helpers (`utc_now()`, `format_db_timestamp()`, `parse_db_timestamp()`) |
| `logging_config.py` | Structured logging to stdout, quiets APScheduler/Uvicorn noise |

### Backend Routes (`backend/routes/`)

| Route file | Endpoints |
|------------|-----------|
| `auth.py` | POST login/logout, GET me/csrf — session cookie auth, account lockout (5 failures → 15min) |
| `jobs.py` | CRUD + run trigger + dry run + stop + preview + per-job runs — joins latest run status, supports tag filtering |
| `runs.py` | GET runs with paging and filters (`{total, runs}`), GET run log and status (last 50KB) |
| `stats.py` | Dashboard: totals, success rate, 7-day daily breakdown |
| `users.py` | Admin CRUD — password strength validation (8+ chars, mixed case + digit) |
| `transfer.py` | SSH test, file browser (local with BROWSE_ROOTS whitelist / remote via SSH ls), job export/import, audit log |
| `crontab.py` | Scan system crontab for rsync lines, import as jobs |
| `backup.py` | Download/restore SQLite DB (creates safety backup before restore), automatic backup status |
| `notifications.py` | Admin only: list alert channels, send a test alert |
| `metrics_route.py` | GET /metrics and /api/metrics — Prometheus text format, needs a session or `RYNCTL_METRICS_TOKEN` |
| `health.py` | GET /api/health — checks database, scheduler and job runner; 503 when degraded |

### Frontend (`frontend/src/`)

| File/Dir | Purpose |
|----------|---------|
| `App.jsx` | SPA root — session restore via GET /api/auth/me, hash-based routing, admin page guards |
| `lib/api.js` | Fetch wrapper with CSRF token management (auto-fetched on first mutation) |
| `lib/store.js` | Preact Signals: user, page, jobs, stats, runs, modal, theme (dark/light, localStorage) |
| `lib/utils.js` | formatBytes, timeAgo, describeCron (5-field → English), buildRsyncCommand, escapeHtml |
| `lib/flags.js` | 15 rsync flags with descriptions, DEFAULT_FLAGS: [-a, -v, -h] |
| `lib/hooks.js` | `usePolling()` — refresh while the tab is visible |
| `lib/icons.jsx` | SVG icon components |
| `pages/Login.jsx` | Username/password form |
| `pages/Dashboard.jsx` | 4 stat cards + 7-day runs chart + recent runs |
| `pages/Jobs.jsx` | Job table with search/filter/sort, actions (run/edit/clone/delete) |
| `pages/CreateJob.jsx` | Two-column job form with live command preview, file browser, cron description |
| `pages/Runs.jsx` | Run history with server-side filters and paging, log dialog that follows running jobs |
| `pages/Users.jsx` | User management table (admin only) |
| `pages/Settings.jsx` | SSH test, import/export, crontab scan, backup/restore (admin only) |
| `pages/Crontab.jsx` | System crontab viewer — lists scanned rsync lines, import as jobs |
| `pages/Flags.jsx` | Read-only reference describing every rsync flag from `lib/flags.js` |
| `components/` | Sidebar, Modal (all dialogs use it), JobModal, UserModal, LogDialog, DryRunDialog, FileBrowser, ConfirmDialog, WeekChart, Button + PageHeader, StatusBadge, SearchInput, Toast |

Built assets → `static/dist/`, served by FastAPI with Brotli/Gzip content negotiation.

### Rsync Execution Flow

1. `enqueue_job(job_id)` → checks not already running/queued → adds to `_queue`
2. Worker thread dequeues → `run_rsync_job(job_id)`
3. Creates `job_runs` row (status=running) with thread lock
4. `build_rsync_command()` → `subprocess.Popen` with stdout/stderr capture
5. `communicate(timeout=max_runtime)` → parse stats → update row (success/failed)
6. If failed + retry configured → re-enqueue with attempt count
7. Send alerts if configured
8. Log to `{DATA_DIR}/logs/job_{id}_{timestamp}.log`

A dry run (`enqueue_job(id, "dry-run")`) takes the same path with `--dry-run`, but is stored with `dry_run = 1` and left out of statistics, retries, alerts, and missed-run checks. A real run that comes due meanwhile starts right after it.

Exit codes: 0=success, -1=exception, -2=timeout, -3=stale/interrupted, -4=stopped by user, -5=missed schedule

### Database Schema (SQLite)

| Table | Key columns |
|-------|------------|
| `users` | id, username, password_hash, role (admin/rsync/readonly), failed_login_attempts, lockout_until |
| `sessions` | token (PK, 64-char hex), user_id, csrf_token, expires_at |
| `jobs` | id, name, source, destination, remote_host, ssh_port/key, flags, exclude_patterns, bandwidth_limit, custom_flags, tags, schedule_cron/enabled, retry_max/delay, max_runtime, alert_after_days, stale_alerted_at |
| `job_runs` | id, job_id, status, attempt, dry_run, started/finished_at, exit_code, bytes/files_transferred, total_size, log_file, error_message |
| `pending_retries` | job_id (PK), attempt, due_at — resumed on startup |
| `app_state` | key (PK), value — `last_alive` heartbeat for spotting missed schedules |
| `audit_log` | id, user_id, username, action, target_type/id, details, created_at |

Schema auto-applied on first startup. New columns added via `ALTER TABLE IF NOT EXISTS` pattern in `database.py`. Admin user seeded if DB is empty, password from `RYNCTL_ADMIN_PASSWORD`, which is required — there is no default.

### Roles

| Role | View | Run jobs | Create/Edit/Delete | Manage users |
|------|------|----------|-------------------|--------------|
| `admin` | Yes | Yes | Yes | Yes |
| `rsync` | Yes | Yes | Yes | No |
| `readonly` | Yes | No | No | No |

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `RYNCTL_PORT` | `8080` | HTTP port |
| `RYNCTL_SECRET` | **required** | HMAC key for signing session cookies. Startup fails unless it is 32+ chars and not a placeholder |
| `RYNCTL_ADMIN_PASSWORD` | **required** | Initial seeded admin password (only on first DB creation). Startup fails unless it is 8+ chars with upper, lower, and a digit, and not a placeholder |
| `RYNCTL_SECURE_COOKIES` | `false` | Set `Secure` flag on session cookie (enable for HTTPS) |
| `RYNCTL_DATA_DIR` | `/data` | SQLite DB + logs directory |
| `RYNCTL_LOG_LEVEL` | `INFO` | Python log level |
| `RYNCTL_RATE_LIMIT_RPM` | `120` | API rate limit per session, or per IP without one |
| `RYNCTL_SESSION_DAYS` | `7` | Session token expiry |
| `RYNCTL_MAX_LOGIN_ATTEMPTS` | `5` | Lockout threshold |
| `RYNCTL_LOCKOUT_MINUTES` | `15` | Lockout duration |
| `RYNCTL_JOB_TIMEOUT` | `0` | Job timeout (0=disabled) |
| `RYNCTL_MAX_CONCURRENT_JOBS` | `2` | Jobs that may run at the same time |
| `RYNCTL_SCHEDULE_GRACE_MINUTES` | `60` | Run schedules missed by up to N minutes; older ones are recorded as missed |
| `RYNCTL_RUN_RETENTION_DAYS` | `0` | Prune job_runs + logs older than N days (0=keep forever) |
| `RYNCTL_WEBHOOK_URL` | — | POST on job finish (empty=disabled) |
| `RYNCTL_WEBHOOK_EVENTS` | `failure` | `failure`, `success`, or `all` |
| `RYNCTL_NOTIFY_EVENTS` | `failure` | Same choices, for chat and email |
| `RYNCTL_SLACK_WEBHOOK_URL`, `RYNCTL_DISCORD_WEBHOOK_URL` | — | Chat webhooks |
| `RYNCTL_TELEGRAM_BOT_TOKEN`, `RYNCTL_TELEGRAM_CHAT_ID` | — | Telegram bot |
| `RYNCTL_SMTP_HOST/PORT/SECURITY/USER/PASSWORD/FROM`, `RYNCTL_EMAIL_TO` | —, port `587`, `starttls` | Email |
| `RYNCTL_BACKUP_KEEP` | `7` | Daily database copies to keep (0=off) |
| `RYNCTL_BACKUP_DIR` | `{DATA_DIR}/backups` | Where they go; off limits to jobs |
| `RYNCTL_BROWSE_ROOTS` | — | Comma-separated allowed local browse paths |
| `RYNCTL_METRICS` | `true` | Enable Prometheus `/api/metrics` |
| `RYNCTL_METRICS_TOKEN` | — | Bearer token for scraping metrics (empty=signed-in users only) |

## Security

- **Passwords**: PBKDF2-SHA256, 100k iterations, random 16-byte salt
- **Sessions**: 64-char hex tokens, stored as SHA-256 hashes, HMAC-signed HttpOnly cookies (`token.signature`), SameSite=Lax, optional Secure
- **Single-process**: job runner (worker threads) + rate limiter are per-process — run a single Uvicorn worker
- **CSRF**: Separate per-session tokens, required on all mutations (except login)
- **Rate limiting**: Sliding window (60s) per session, per IP for login and visitors, configurable RPM
- **Account lockout**: 5 failed attempts → 15min lockout
- **Path browsing**: Validated against BROWSE_ROOTS whitelist + symlink resolution
- **Subprocess**: rsync commands built from validated job data (`ssh_port` numeric, `-e`/`--rsh`/`--rsync-path` rejected in flags, including clustered short flags such as `-ae`), `--stats` always appended. `ssh_key` and hosts cannot carry extra ssh options, and jobs cannot use the data directory, `/proc`, the SSH folder, or the app's own files; checked on save and again on each run

## Key Conventions

- All API routes prefixed with `/api`
- SQLite schema auto-migrates on startup via `database.py`
- Frontend built separately → `static/dist/` → served by FastAPI with Brotli/Gzip
- npm is the canonical package manager (`npm ci --legacy-peer-deps`, used by Docker/CI); `frontend/package-lock.json` is the source of truth
- Hash-based routing (`#dashboard`, `#jobs`, etc.)
- Preact Signals for reactive state (no Redux)
- Change page with `navigate()` and close the job form with `leaveForm()` (`lib/store.js`), so unsaved edits are not lost
- Tables use the `data-table` class with a `data-label` on each cell; below 1024px rows become cards
- Forms use `document.getElementById()` pattern (not controlled components)
- CSS variables for theming (dark/light, accent colors)
- JetBrains Mono for code, Inter for UI text
- Middleware order: SecurityHeaders → RequestLogging → RateLimit → CSRF → BodyLimit (outermost first)
- Security headers (X-Content-Type-Options, X-Frame-Options, Referrer-Policy, CSP) on all responses; HSTS when `RYNCTL_SECURE_COOKIES=true`
- Startup lifespan: init DB → recover interrupted runs → start scheduler → load cron schedules
- Remote origin: `git@github.com:dragonfoxsl/rynctl-monitor.git`
- Commit messages must not mention Claude, AI assistants, or include co-author/"generated by" trailers
