# rynctl-monitor Roadmap

> Feature roadmap and implementation plan for rynctl-monitor.
> Last updated: 2026-12-23. Statuses describe the current tree, not intent from
> the original March plan.

---

## Phase 1 — Core Functionality

| # | Feature | Scope | Status |
|---|---------|-------|--------|
| 1.1 | **WebSocket live job output** — Real-time streaming of rsync output while jobs are running, replacing polling | Backend (WebSocket endpoint) + Frontend (live log viewer) | Pending |
| 1.2 | **Per-job webhook configuration** — Each job can optionally have its own webhook URL and event triggers (success, failure, all), overriding the global webhook | DB schema migration + JobModal UI + rsync.py notification logic | Pending |
| 1.3 | **Dry-run mode** — `rsync --dry-run` button to preview what would be transferred before committing to a real sync | UI button on job card + backend endpoint returning parsed dry-run output | Implemented |
| 1.4 | **Keyboard shortcuts** — Global shortcuts for common actions: `n` = new job, `r` = refresh, `/` = search, `Esc` = close modals | Frontend event listener | Pending |
| 1.5 | **Mobile responsive layout** — Responsive CSS so the app is usable on tablets and phones; collapsible sidebar, stacked tables on small screens | CSS media queries + layout refactor | Implemented: slide-in menu and stacked tables, covered by Playwright |

---

## Phase 2 — UX Improvements

| # | Feature | Scope | Status |
|---|---------|-------|--------|
| 2.1 | **Job groups / folders** — Organize jobs into named groups (e.g., by server, project, or environment) with collapsible sections in the job list | DB: `job_groups` table + UI: group selector in JobModal, grouped list view | Pending |
| 2.2 | **Bulk actions** — Select multiple jobs and run, pause, or delete them in one action | Jobs page: checkbox column, floating action bar | Pending |
| 2.3 | **Job history graphs** — Visual sparkline or bar chart showing transfer size and duration over the last N runs for each job | Frontend charting (lightweight, no heavy library) | Pending |
| 2.4 | **Dark / light theme toggle** — User-selectable theme with persistence; dark theme is current default | CSS variables + persisted frontend state | Implemented and covered by Playwright |

---

## Phase 3 — Security & Operations

| # | Feature | Scope | Status |
|---|---------|-------|--------|
| 3.1 | **Encrypted SSH key storage** — Store SSH key paths encrypted at rest in the database using AES-256, decrypted only at job execution time | Backend crypto module + DB migration | Pending |
| 3.2 | **Session timeout configuration** — Expose session expiry duration in the Settings UI (admin only), persisted to config | Settings page UI + backend config endpoint | Pending |
| 3.3 | **Scheduled DB self-backup** — Automatic periodic SQLite backup to a configurable location with retention policy | Backend scheduler task + config options | Implemented |
| 3.4 | **Multi-node support** — Register remote "agent" nodes and dispatch rsync jobs to run from different source servers, not just the host running the web UI | Major architecture: agent protocol, node registration, job routing | Pending |

---

## Phase 4 — Testing & CI

| # | Feature | Scope | Status |
|---|---------|-------|--------|
| 4.1 | **Expand Playwright E2E tests** — Broaden UI/API coverage beyond login, job CRUD, theme, accessibility, and scheduler smoke | `tests/e2e/` specs | In progress; core flows run in CI, but the full matrix listed here is not complete |
| 4.2 | **Python pytest unit tests** — API and backend regression coverage | `tests/unit/` with pytest + httpx | Implemented and run in CI; further coverage remains ongoing |
| 4.3 | **CI pipeline** — Test, audit, build, Playwright, and scheduled-job smoke on push/PR | `.github/workflows/ci.yml` | Implemented; no Ruff/ESLint jobs are currently configured |

---

## Completed Features (already implemented)

- Health check endpoint (`GET /api/health`)
- Global alerts by webhook, Slack, Discord, Telegram, and email (configurable via env vars)
- Alert when a job has had no successful run for a number of days
- Rate limiting middleware
- Audit logging (user actions tracked in `audit_log` table)
- SSH connection test button in job modal
- File browser (local + remote via SSH)
- Job import/export (JSON)
- Database backup/restore (download/upload)
- Cron schedule with plain English description
- Playwright test scaffolding
- Docker multi-stage build + GHCR publish workflow
- Role-based access control (admin / rsync / readonly)
- CSRF protection
- Login lockout after failed attempts
- Security response headers
- Configurable run/log retention (`RYNCTL_RUN_RETENTION_DAYS`)

---

## Excluded

- **2FA / TOTP** — Not planned for this release
- **Prometheus metrics removal** — Removed from scope change; metrics are currently implemented and documented
