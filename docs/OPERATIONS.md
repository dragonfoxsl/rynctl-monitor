# Production Operations

This guide covers the operational checks that should exist before exposing
Rynctl Monitor beyond a local development machine.

## Deployment Baseline

- Run a single application instance. The scheduler and job runner are
  in-process, so multiple Uvicorn workers or multiple app replicas can duplicate
  scheduled executions.
- Serve the app behind HTTPS. Set `RYNCTL_SECURE_COOKIES=true` when TLS is
  terminated before the browser.
- Keep the app behind private access where possible: VPN, Tailscale, Cloudflare
  Access, or a similar identity-aware proxy.
- Behind a reverse proxy, set `FORWARDED_ALLOW_IPS` to the proxy's address as the
  app sees it. Without it, every visitor shares one login rate limit, because all
  requests appear to come from the proxy. Use `*` only if nothing but the proxy
  can reach the port.
- Set a strong `RYNCTL_SECRET` before first production start:

  ```bash
  openssl rand -hex 32
  ```

- Set a `RYNCTL_SECRET` of at least 32 characters and an `RYNCTL_ADMIN_PASSWORD`
  with at least eight characters, uppercase, lowercase, and a number.

## Container Hardening

The production container drops to the unprivileged `rynctl` user before starting
Uvicorn. The entrypoint runs as root only long enough to create and repair
ownership for `/data` and `/home/rynctl`.

The default Compose file also:

- mount `/data` as the only persistent writable volume,
- use a tmpfs for `/tmp`,
- make the root filesystem read-only,
- drop Linux capabilities,
- enable `no-new-privileges`.

Host sync paths must be mounted explicitly and their permissions must allow UID
`10001` to read source paths and write destination paths. SSH keys should be
mounted under `/home/rynctl/.ssh`.

A key copied straight from your own `~/.ssh` is usually readable only by you, so
the container cannot use it. Make a copy that UID `10001` owns and mount that:

```bash
mkdir -p ssh
sudo install -o 10001 -g 10001 -m 600 ~/.ssh/id_rsa ssh/id_rsa
```

The first time a job connects to a server, that server's host key is saved in
`/data/known_hosts`. If the key changes later, the job fails instead of
connecting. After a planned server rebuild, remove its line from that file. To
check keys yourself up front, mount a `known_hosts` file as shown in
`docker-compose.yml`.

## Job Permissions

Treat the `rsync` role as trusted. Its jobs run as the same user as the app, so
they can read and write any mounted path that user can. Jobs are refused when a
path is, or contains, the app's data directory, and when it is inside `/proc`, the
app's SSH folder, or its program files. A job may still copy a parent of the SSH
folder, such as a whole home directory, and that takes the private keys along.

These checks cannot see symlinks nested inside a directory, so avoid `--copy-links`
and `--keep-dirlinks` on directories that untrusted people can write to. Someone with
the `rsync` role can combine the two, so give that role only to people you would
trust with an admin account.

## Upgrading From v0.0.2

- Everyone has to sign in again, because session tokens are now stored hashed.
- Numeric cron weekdays now follow standard cron: `0` and `7` are Sunday, `1` is
  Monday. Earlier versions ran them a day late, so undo any schedule you shifted
  to compensate.
- v0.0.2 created an `admin` user with the password `admin`. An upgrade keeps that
  password, so change it.
- Jobs whose source is `/` are refused, because `/` contains the data directory.

## Upgrading From v0.1.0

- Max Retries now counts retries only. A job set to 1 runs up to twice; before,
  1 meant no retry at all.
- Schedules follow `TZ`. If your environment or `.env` already sets it, Docker
  schedules move from UTC to that zone.

## Upgrading From v0.1.0 To Later Versions

- `/api/metrics` and `/metrics` are no longer public. Set `RYNCTL_METRICS_TOKEN`
  and send it from Prometheus as shown below.
- `/docs`, `/redoc`, and `/openapi.json` are gone.
- `/api/health` returns 503 when degraded, instead of 200.
- `GET /api/runs` returns `{"total", "runs"}` instead of a plain list.
- Schedules missed by up to an hour now run at startup. Set
  `RYNCTL_SCHEDULE_GRACE_MINUTES` if a late start would be a problem.
- Webhooks now also fire for missed, interrupted, and refused runs.
- Changing a user's password signs out their other sessions.

## Upgrading From v0.1.1 To v0.2.0

- A copy of the database is made every day in `/data/backups`, keeping seven. Set
  `RYNCTL_BACKUP_KEEP=0` to turn this off.
- The webhook payload has a new `message` field, and two new events: `stale` and
  `backup_failed`. They have no `run` object, and `failure` or `all` includes them.
- Run history lists include dry runs, marked with `dry_run`. Totals leave them out.
- `RYNCTL_RUN_RETENTION_DAYS` now keeps each job's last successful run.

## Upgrading From v0.2.0 To v0.2.1

- Saved jobs are checked again on each run, so a job that uses something newly refused
  fails with "Job settings rejected". Refused now are `/proc`, the SSH folder, a
  destination that contains the SSH folder, the app's program files, `--old-args`,
  a bare `--`, and a Remote Host with a `/` in it.
- If you start the container with `docker run`, recreate it with the options now shown
  in the README. They make everything except `/data`, `/tmp`, and your mounts read-only.
- Request bodies are limited to 64 KB before sign-in and 10 MB after it. Restoring a
  database still accepts 100 MB.
- If your Rynctl Monitor has users with the `rsync` or `readonly` role whom you do not
  fully trust, change the admin password, `RYNCTL_SECRET`, and any alert tokens.

## Upgrading From v0.2.1 To v0.2.2

- A schedule with both a day of month and a weekday now runs when either one matches,
  as cron does. Before, both had to match, so `0 0 1 * 1` only ran when the 1st was a
  Monday. Check such schedules before upgrading, because they will run more often.
- SSH jobs fail about a minute after the server stops answering, instead of waiting
  forever, so they now alert and retry.
- Data sizes are now right for jobs that use `-h`, which the default flags do. Runs
  recorded by earlier versions keep the wrong sizes.

## Alerts

Fill in the settings of the channels you want, restart, then use **Send Test Alert**
under Settings. Addresses and tokens are never shown in the interface or the log.

- **Slack:** create an app with an incoming webhook and set `RYNCTL_SLACK_WEBHOOK_URL`.
- **Discord:** in the channel's settings, add a webhook under Integrations and set
  `RYNCTL_DISCORD_WEBHOOK_URL`.
- **Telegram:** create a bot with `@BotFather`, send it a message, and set
  `RYNCTL_TELEGRAM_BOT_TOKEN` and `RYNCTL_TELEGRAM_CHAT_ID`.
- **Email:** set `RYNCTL_SMTP_HOST`, `RYNCTL_EMAIL_TO`, and the sign-in your provider
  needs. Gmail and similar services want an app password, not your normal one.

Failed runs only alert if something runs. To hear about a job that has gone quiet,
set **Alert After Days Without Success** on it. It checks hourly, alerts once when the
limit passes, and repeats each time that many days pass again.

None of this works while the app itself is down, so also watch `/api/health` from
another machine.

## Missed Schedules

If the app was down or busy at a scheduled time, the job runs once as soon as it
can, up to `RYNCTL_SCHEDULE_GRACE_MINUTES` late. Anything older is not run. It is
recorded as a failed run with exit code `-5` and sent to the webhook, so a gap in
backups is never silent.

## Automatic Database Backups

The app copies its database once a day to `/data/backups/rynctl_auto_<date>_<time>.db`
and keeps the newest seven. A copy on the same disk does not survive losing that disk,
so mount a folder from another one and point `RYNCTL_BACKUP_DIR` at it. UID `10001`
must be able to write there, and jobs are not allowed to use it.

The copies hold password hashes and job settings, but not run logs or SSH keys. To
restore one, copy it out and upload it under Settings:

```bash
docker compose cp rynctl-monitor:/data/backups/ ./rynctl-backups
```

If a copy fails, an alert goes out at most once a day.

## Backup And Restore Drill

Export a database snapshot:

```bash
curl -fS -b cookies.txt http://localhost:8080/api/backup/download -o rynctl.db
```

Restore through the API from a known-good backup:

```bash
curl -fS -b cookies.txt \
  -H "X-CSRF-Token: $CSRF_TOKEN" \
  -F "file=@rynctl.db" \
  http://localhost:8080/api/backup/restore
```

After restore:

```bash
curl -fS http://localhost:8080/api/health
docker compose logs --tail 100 rynctl-monitor
```

For a container-level emergency restore, stop the container, replace
`/data/rynctl.db` from a verified backup, then start the container and check
`/api/health`.

## Observability

Health check:

```bash
curl -fS http://localhost:8080/api/health
```

It returns 503 when the database, the scheduler, or the job runner has stopped
working, and Docker then marks the container unhealthy.

Prometheus scrape example, with the value of `RYNCTL_METRICS_TOKEN` as the
credentials:

```yaml
scrape_configs:
  - job_name: rynctl-monitor
    metrics_path: /api/metrics
    authorization:
      credentials: your-metrics-token
    static_configs:
      - targets: ["rynctl-monitor.example.com"]
```

Docker logging example:

```yaml
services:
  rynctl-monitor:
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "5"
```

Alert on:

- container unhealthy or restarting,
- `/api/health` not returning 200,
- low disk space on the `/data` volume,
- repeated failed job runs,
- backup export or restore failures.

## Release And Rollback

The `docker-publish.yml` workflow runs backend tests, frontend audit/build,
e2e package audit, and the Dockerized browser suite before publishing a tag to
GHCR. It then publishes a GitHub release with that version's section of `CHANGELOG.md`, so
write the section before tagging.

Release:

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

Rollback:

```bash
docker compose pull
docker compose up -d
```

Pin the image tag in production instead of using `latest` when rollback speed
matters.
