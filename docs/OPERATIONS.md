# On-demand web app operations

The PRD is [PRD.md](../PRD.md). The application is hosted on this Mac and is
available only during an explicitly started session. There is no launchd service.

## First local start

1. Open Docker Desktop and wait for the engine to be ready.
2. From the repository, run `./start.sh`.
3. Open the printed URL, normally http://localhost:8080.
4. Select a county, upload a CSV, review it, then start the lookup.
5. Download the CSV from the job page. Closing the browser does not cancel work.
6. Run `./stop.sh` when finished. It saves current work before stopping.

The first start builds the image and downloads dependencies, so it can take several
minutes. Later starts reuse the image. Dependency/Dockerfile changes trigger a
rebuild; `./start.sh --build` forces one. Source is mounted read-only, so restart
the session after changing Python or web files. Never change processing code in
the middle of a live job; stop safely first.

If port 8080 is occupied, start with `LOOKUP_WEB_PORT=8001 ./start.sh` or set that
value in `.env`. The printed URL reflects the selected port. Stop an existing
session before changing its port. `./stop.sh` remembers the active session's port.

Both launchers recover locks left by terminated launchers. Repeated start/stop
commands are safe. To inspect activity: `docker compose logs -f lookup worker`.
For a summary: `docker compose exec -T lookup python -m lookup.control status`.

## Data and recovery

`data/app/jobs.sqlite3` stores the queue, ownership, processing settings and parcel
checkpoints. `data/app/jobs/<id>/` contains the original upload, raw pages and
exports. These paths and secrets are excluded from Git and image build contexts.
The previous CLI `data/cache` and `out` locations continue to work.

The worker commits each completed parcel. A normal stop marks unfinished work
paused. A forced exit is reconciled to interrupted on the next worker start.
Open My jobs and choose Resume. Interrupted jobs require that explicit action;
queued jobs run when the application is started again. Retrying partial jobs reuses
compatible validated records and retries failed work. Old code/settings/expired
checkpoints are refreshed rather than silently reused.

The normal stop allowance is 180 seconds. Browser/network operations are bounded;
if Docker or the Mac is forcibly stopped, only work not committed can require a
retry. Keep the lid open during use. The macOS idle-sleep assertion is released
when the stack stops; it cannot prevent power loss, forced sleep or shutdown.

Results persist until deleted through the job page. Deleting a job is permanent
and removes its uploaded file, records and exports. Downloads from paused or
partial jobs contain only validated rows; the UI shows unresolved work separately.
CSV downloads escape spreadsheet formula prefixes. Raw values remain in SQLite.

## One-time invited-user setup

1. Add your domain's DNS zone to Cloudflare, preserving existing records.
2. In Cloudflare Zero Trust, add an Access self-hosted application for a hostname
   such as `lookup.example.com`.
3. Explicitly enable the One-time PIN identity provider and allow only the invited
   email addresses. Do not add a public bypass policy for the application/API.
4. Record the Access team domain and application audience (AUD).
5. Create a persistent named, remotely managed Cloudflare Tunnel, such as
   `address-lookup`. You do not need to install a system cloudflared service.
6. Route the hostname to `http://lookup:8000`. That is the Compose service address,
   not `localhost` inside the tunnel container.
7. Create `secrets/cloudflare-tunnel-token` with an editor and paste only the
   connector token, not a command containing it. Restrict it with
   `chmod 600 secrets/cloudflare-tunnel-token`. Keep it out of terminal history/Git.
8. Add these settings to the ignored `.env` file (examples are in `.env.example`):

   - `LOOKUP_CF_TEAM_DOMAIN=your-team.cloudflareaccess.com`
   - `LOOKUP_CF_AUDIENCE=your-application-audience`
   - `LOOKUP_ALLOWED_EMAILS=owner@example.com,tester@example.com`
   - `LOOKUP_PUBLIC_HOSTNAME=lookup.example.com`

9. Stop any local session, then run `./start.sh --share`.
10. Wait for the connector readiness check and open the printed HTTPS URL.
11. Verify an invited email can sign in and an uninvited email cannot. Test with
    two invited identities that one cannot retrieve the other's job or download.

The backend also verifies the Access JWT signature, issuer, audience, expiry and
email allowlist. A plain email header does not authenticate anyone. In shared mode,
use the public Access URL even on your Mac; localhost does not bypass authentication.
Local-owner history and each Access identity's history are separate.

`./stop.sh` closes shared and local sessions. The named tunnel, DNS and Access rules
remain configured. While the Mac/app is off, the hostname is unavailable; there is
no separately hosted offline page in this release.

Tunnel is available on Cloudflare's free plan. Check Access account allowances and
domain fees before inviting users. No paid VM is required for this hosting model.

## Backup, restore and updates

- Stop with `./stop.sh` before copying all of `data/app/` to a backup location. Include
  the SQLite WAL/journal files if present; never copy just the database during writes.
- Back up `.env` and the token separately in secure storage. Do not add them to Git.
- Restore with the application stopped, restoring the whole application directory.
- Back up before upgrading. Start the updated version locally, verify its version
  at `/health`, then check a small county lookup before starting a shared session.
- Older application binaries refuse a newer database schema; restore a matching
  backup when rolling back a schema-changing release.
- The app has no inbound public port. Its published host port is localhost-only;
  invited traffic reaches it through the authenticated tunnel.

## Development checks

Install Python requirements in the existing virtualenv, then run
`python -m pytest -q tests` and `python -m lookup selftest`.

For a direct local development session, start the web server with
`python -m lookup serve`, open the queue using `python -m lookup.control open`, and
run `python -m lookup.worker` in a second terminal. Stop the worker with SIGTERM.
The Docker launchers are the supported single-command operator workflow.

Offline tests use captured fixtures and must never be represented as real county
results. A public pilot also needs live county checks and real Access/tunnel tests
with owner-supplied credentials. The app itself exposes no fixture/demo lookup mode.

## Official references

- https://developers.cloudflare.com/tunnel/get-started/
- https://developers.cloudflare.com/tunnel/reference/run-parameters/
- https://developers.cloudflare.com/cloudflare-one/integrations/identity-providers/one-time-pin/
- https://docs.docker.com/reference/compose-file/container-spec/#stop_grace_period
