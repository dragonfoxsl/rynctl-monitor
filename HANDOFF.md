# Rynctl Monitor Handoff

## Current State

- Default branch: `main`
- Remote: `git@github.com:dragonfoxsl/rynctl-monitor.git`
- `v0.2.2` was tagged on 2026-12-31 at `fe73906`. Before relying on it, check that the
  release workflow passed and that `0.2.2`, `0.2`, and `latest` in GHCR are the same image.
- CI runs on push, pull request, manual dispatch, and Fridays at `03:00 UTC`.
- Current CI runs backend tests, frontend build/audit, package audit, Python
  audit (`pip-audit`), and the Dockerized browser/API and scheduler smoke
  suites. Tag builds repeat these gates before publishing an image.
- Runners are pinned to `ubuntu-24.04`; `ubuntu-latest` migrates to Ubuntu 26
  from 2026-10-19, so bump this deliberately after testing the Docker e2e job.
- The Playwright image tag is derived from `@playwright/test` in
  `tests/package.json` via the `PLAYWRIGHT_VERSION` build arg. Never hardcode a
  version in `Dockerfile.test`; run the e2e suite through `make e2e-tests` or
  export `PLAYWRIGHT_VERSION` first.

## Maintainer Rules

- Never add AI co-author trailers to commits.
- Keep `README.md` and this `HANDOFF.md` updated with each change.
- Keep public README content focused on users and contributors. Put agent instructions,
  branch state, dated PR lists, and operational handoff notes in `HANDOFF.md` or `AGENTS.md`.
- Follow the `os-download` public README style for future README creation or major rewrites.
- Preserve existing support links, but do not add new Ko-fi/donation content unless explicitly requested.
- Follow secure development practices for Python, JavaScript, Docker, and GitHub Actions.
- Keep code and configuration files under 1000 lines, and normal documentation under 2000 lines.
- Add concise comments only for non-obvious behavior, security decisions, or integration details.
- Before pushing, check configured GitHub Actions and Dependabot status for failures or open alerts.

## Release Steps

1. Merge the fixes, then a pull request with the version's `CHANGELOG.md` section and its
   upgrade notes in `docs/OPERATIONS.md`. The release job fails without the changelog section.
2. Wait for `main` to go green, then push the `vX.Y.Z` tag on the merged commit.
3. Check that the version, minor, and `latest` tags in GHCR are the same new image. If the
   run fails for an outside reason, re-run its failed jobs instead of moving the tag.

`main` requires one approving review, and authors cannot approve their own pull request.

## Verification Baseline

- Backend tests: `docker compose --profile tools run --build --rm backend-tests pytest -q`
- Browser/API tests: `RYNCTL_PORT=18080 make e2e-tests`
- Local runs: also export `COMPOSE_PROJECT_NAME=rynctl-monitor-test` plus test-only
  `RYNCTL_SECRET` / `RYNCTL_ADMIN_PASSWORD` (the CI values work). Without the project
  name, `make e2e-tests` reuses the real `rynctl-monitor_rynctl-data` volume, whose
  stored admin password will not match, and CI-style `down -v` would delete it.
  Clean up with `docker compose --profile tools down -v --rmi local` under the same name.
- Python audit: `pip-audit -r requirements.txt -r requirements-dev.txt`
- Frontend audit: `cd frontend && npm audit --audit-level=low`
- E2E package audit: `cd tests && npm audit --audit-level=low`

## Latest Verification

- 2026-12-31, v0.2.2: sizes printed with a unit are read correctly, SSH commands have
  connect and keepalive limits (`ssh_options()` in `backend/ssh.py`), and cron day of
  month and weekday are ORed (`build_cron_trigger()`). With `-hh`, sizes still read 2 to
  11% low, because rsync prints the same letters for units of 1024. Checked against real
  SSH servers that were paused and powered off mid-copy. Full backend and browser suites
  passed in CI.

- 2026-12-23, v0.2.0: dry runs, alerts to Slack, Discord, Telegram, and email, an alert
  for jobs with no successful run in a set number of days, and daily database copies.
  Images are built for ARM64 too, and tag builds publish the matching `CHANGELOG.md`
  section as a GitHub release, failing if there is none. Message formats were checked
  against local test servers, not the real chat services.
  Full run: 207/207 backend, 61/61 e2e, audits clean.

- 2026-12-23, production re-check: schedules missed by a short outage run late and
  longer gaps are recorded and reported, every kind of failed run sends the webhook,
  imports are all-or-nothing, and logs can be followed live. Health returns 503 when
  degraded, metrics need a session or token, the API docs are off, and database files
  are private. The interface works on phones, dialogs share one `Modal`, unsaved job
  edits are protected, and fonts are bundled instead of loaded from Google.
  `docs/OPERATIONS.md` lists what changes for people upgrading.
  Full run: 176/176 backend, 58/58 e2e, audits clean.
  The expired-session browser test then failed once on `main`, because a jobs request
  could end the session before the click. It now waits for loading to finish first.

- 2026-12-23, backup reliability: jobs to a new SSH host work and changed host keys
  are refused, pending retries survive a restart, run times are right outside UTC,
  `TZ` sets the schedule zone, and restore no longer loses changes left in the
  write-ahead log. `tests/unit/test_ssh_transfers.py` needs `openssh-server` and is
  skipped without it. Full run: 142/142 backend, 35/35 e2e, audits clean.

- 2026-12-23, release blockers: flags reach rsync as separate arguments, numeric
  cron weekdays follow cron, SSH option injection and data directory access are
  refused, session tokens are stored hashed, jobs can be stopped and run two at a
  time, and the job form keeps its fields. Preact 11 dropped automatic `px` on
  numeric styles; `frontend/src/lib/stylePx.js` restores it. The
  `node-html-parser` override clears the npm audit and can go once
  `vite-prerender-plugin` moves past 6.x.
  Full run: frontend build OK, 124/124 backend, 35/35 e2e, npm audits clean.

- 2026-11-30, `main` after #25, #26, #29 and #31: the fastapi 0.162 / httpx2 2.16
  bump broke `test_unsigned_or_tampered_cookie_is_rejected` (CI red). Root cause was
  the test, not the app: `cookies.set()` added a domain-less cookie next to the signed
  login cookie, the client sent both, and Starlette keeps the last value. httpx2 2.13
  happened to send the raw one last; 2.16 sends the signed one last. The test now
  clears the jar, asserts the exact `Cookie` header, and checks a signed control. It
  passes on httpx2 2.13.1 and 2.16.0 and fails against a mutant `unsign_token()` that
  accepts unsigned tokens. Full run: frontend build OK, 69/69 backend, 32/32 e2e plus
  the scheduler proof, `pip-audit` clean, npm audits clean at `low`.
- CI hardening and Playwright single-sourcing: 69 backend tests passed;
  `pip-audit` clean; frontend and e2e package audits clean; the e2e image built
  from the derived `PLAYWRIGHT_VERSION` and reported Playwright 1.64.0.

- 2026-12-30, security review, branch `claude/project-thread-9lhmnm`: job validation reads
  rsync options with their values (`_flag_values()` in `backend/validation.py`), child
  processes get `child_env()`, and `BodyLimitMiddleware` is the innermost middleware. A new
  rsync option that takes a separate value has to be added to `_VALUE_OPTS`. Full backend
  suite, npm audits and `pip-audit` clean; see the pull request for the browser suite.

## Known Bugs

Found while testing v0.2.1 on 2026-12-31 and not fixed in v0.2.2:

- Medium: a job saved with `-n` in its flags reports success but copies nothing, so its
  history looks like a working backup. Fix this one first.
- Medium: `--link-dest` and `--backup-dir` paths under `/data` on a remote server are refused
  (`_validate_flag_paths()` in `backend/validation.py`). A relative path works.
- Low: scheduled runs skipped because the job is still running leave no trace in the history.
- Low: `PUT /api/jobs/{id}` accepts a blank name, source, or destination.
- Low: deleting a job leaves its log files in `/data/logs`, and retention never removes them.
- Low: dry-run lists are cut to the last 50 KB without saying so.
- Low: a job with a remote source and a remote destination can be saved and fails with a vague
  message, and a run interrupted by an app restart shows as rsync error 20.

## Not Tested

- Real delivery to Slack, Discord, Telegram, or email, and quiet-job alerts.
- Running the ARM64 image. CI only builds it.
- Safari, Firefox, and screen readers.
- Rolling back an upgrade.

## Open Items

- Dependency updates #44 (npm) and #45 (pip) passed their checks and are open. Package updates
  reach users only in the next tagged release.

- Keep the scheduled-job proof check in the e2e suite when scheduler behavior changes.
- Keep e2e workflow fixture creation after the e2e image build and use `--no-deps` for the test run.
- Keep package-manager audits in CI; GitHub alert availability is not a substitute for a clean lockfile audit.
- Dependency updates from PRs #16-#18 (`browserslist` 4.28.9,
  `baseline-browser-mapping` 2.11.21, `httpx2` 2.12.0) landed via #19.
- `.github/dependabot.yml` is present with grouped weekly updates for npm
  (`/frontend`, `/tests`), pip, and github-actions.
- Dependabot owns `tests/package.json` but not `Dockerfile.test`. The
  `PLAYWRIGHT_VERSION` build arg removes that coupling; a Playwright bump needs
  no Dockerfile change.
