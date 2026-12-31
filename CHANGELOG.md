# Changelog

## 0.2.2 (2026-12-31)

**Check your schedules before you update.** A schedule with both a day of month and a weekday will run more often.

### Changed

- Schedules with both a day of month and a weekday now run when either one matches, as cron does. `0 0 1 * 1` runs on the 1st and on every Monday. Before, it only ran when the 1st was a Monday.

### Fixed

- Jobs over SSH no longer hang forever when the server stops answering. They fail within about a minute, then alert and retry as set.
- Data sizes were far too small for jobs using `-h`, which is in the default options. A 2 GB copy was recorded as 2 bytes. Runs already recorded keep their old sizes.

See [Upgrading From v0.2.1 To v0.2.2](https://github.com/dragonfoxsl/rynctl-monitor/blob/main/docs/OPERATIONS.md#upgrading-from-v021-to-v022) before you update.

## 0.2.1 (2026-12-30)

A security release. Update soon if anyone besides you has an account, or if the app can be reached from outside your network.

### Security

- Stricter checks on job paths and rsync options. Jobs can no longer use `/proc`, the app's SSH folder, or its program files.
- rsync and ssh no longer receive the app's own settings.
- Large requests are refused before they are read, unless the sender is signed in.
- Restoring a backup no longer brings back sessions that had ended.
- Read-only users can no longer list the system crontab, which their menu already left out.
- Failed sign-ins are logged with the address they came from.
- The `docker run` commands in the README now restrict the container the way Docker Compose does.

See [Upgrading From v0.2.0 To v0.2.1](https://github.com/dragonfoxsl/rynctl-monitor/blob/main/docs/OPERATIONS.md#upgrading-from-v020-to-v021) before you update.

## 0.2.0 (2026-12-23)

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
