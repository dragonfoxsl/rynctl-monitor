# Changelog

## 0.2.0 (unreleased)

### New

- **Dry run:** a button on each job shows what a run would copy and delete, without changing anything. You can start the real run from the same window.
- **Alerts in chat and email:** failed runs can go to Slack, Discord, Telegram, and email as well as the JSON webhook. Settings has a button that tests them.
- **Quiet-job alerts:** set a number of days on a job to be told when it has had no successful run for that long, even if its schedule is off.
- **Automatic database backups:** the app copies its own database every day and keeps the newest seven.
- **ARM64 image:** the image now also runs on 64-bit Raspberry Pi OS and AWS Graviton.

### Changed

- The JSON webhook has a new `message` field and two new events, `stale` and `backup_failed`.
- Run retention keeps each job's last successful run.
- The frontend is built with Node 24, and Python packages are up to date.

### Fixed

- `docker compose up` from a fresh clone stopped with "PLAYWRIGHT_VERSION is missing a value".

See [Upgrading From v0.1.1 To v0.2.0](https://github.com/dragonfoxsl/rynctl-monitor/blob/main/docs/OPERATIONS.md#upgrading-from-v011-to-v020) before you update.

## 0.1.1 (2026-12-23)

- Schedules missed during a short outage run late, and longer gaps are recorded and reported.
- The interface works on phones, and unsaved job edits are protected.
- Run history has filters and pages, and logs can be followed live.
- Metrics need a sign-in or a token, and the API docs are off.
- Jobs to new SSH hosts work, retries survive a restart, and `TZ` sets the schedule time zone.

## 0.1.0 (2026-12-23)

- Stuck jobs can be stopped and no longer hold up the others.
- Security fixes for sessions, job validation, and database restore.
