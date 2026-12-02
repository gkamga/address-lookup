# Cloudflare hosting setup

This runbook records the Cloudflare setup for Address Lookup and the steps to
finish or repeat it. The application runs on the owner's Mac in Docker Compose;
Cloudflare Tunnel provides the public hostname and Access protects it. The app is
not deployed to Cloudflare Pages or Workers. The Mac, Docker Desktop, and internet
connection must be available while the app is in use.

Last reviewed: 2026-12-01

## Current configuration and progress

### Confirmed complete

- DigitalPlat registration: `addresslookup.dpdns.org` is Active / Permanent and
  registered through 2027-12-01.
- Public DNS delegation points to the Cloudflare nameservers `chuck` and `ruth`.
- The Cloudflare zone is Active; its authoritative SOA was confirmed from the
  Cloudflare nameserver.
- The Cloudflare Tunnel named `address-lookup` was created.
- A Docker `cloudflared` connector connected successfully. The provided terminal
  output showed Cloudflare connectivity checks passing and the dashboard showed
  the tunnel Healthy with one replica.
- The Access Self-hosted application was created for the zone apex hostname
  `addresslookup.dpdns.org` (no `lookup.` prefix).
- A published application route was saved with hostname
  `addresslookup.dpdns.org` and service `http://lookup:8000`. The `cloudflared`
  output confirmed this route configuration was received.
- The project `.env` contains non-empty values for the Access settings
  (`LOOKUP_CF_TEAM_DOMAIN`, `LOOKUP_CF_AUDIENCE`, `LOOKUP_ALLOWED_EMAILS`, and
  `LOOKUP_PUBLIC_HOSTNAME`). The actual values are intentionally not copied into
  this document. Confirm that the audience was copied from the correct Access
  application's AUD tag and that the email list matches its policy.
- `LOOKUP_PUBLIC_HOSTNAME` should be `addresslookup.dpdns.org`.
- The local web port is set to `LOOKUP_WEB_PORT=8001`; use
  `http://localhost:8001` for local browser access.
- The per-name record limit is set to `LOOKUP_MAX_PARCELS_PER_NAME=100`.
- The tunnel token file `secrets/cloudflare-tunnel-token` exists and is mode
  `0600`. The token is deliberately omitted from this document.

### Verify before inviting users

- The Identity provider screenshot showed a **Cloudflare** identity provider.
  One-time PIN was not confirmed as configured. In Zero Trust, confirm that
  **One-time PIN** exists under **Integrations → Identity providers** and is
  enabled as an Authentication method for the Self-hosted application.
- Confirm the Access application has an **Allow** policy containing the invited
  email addresses. To require PIN sign-in specifically, add a **Require → Login
  Methods → One-time PIN** rule. Do not enable browser-based RDP, SSH, or VNC for
  this web app.
- The project `.env` values were checked for presence, not correctness. Verify
  the team domain, AUD, hostname, and email addresses without sharing them in
  chat or committing them.
- The observed tunnel connector was started with Cloudflare's standalone Docker
  command. A standalone `cloudflared` container is outside the project's Compose
  network and cannot resolve the Compose hostname `lookup`. The route will work
  with the project-managed tunnel container, which joins the same Compose
  network as the app.
- Starting the project with `./start.sh --share` and validating public sign-in
  have not been confirmed in this runbook's source context.

## Architecture and important addresses

| Purpose | Value |
|---|---|
| Public hostname | `addresslookup.dpdns.org` |
| Cloudflare Tunnel name | `address-lookup` |
| Tunnel route service | `http://lookup:8000` |
| Local browser URL | `http://localhost:8001` |
| Compose app service name | `lookup` |
| Container app port | `8000` |

`LOOKUP_WEB_PORT=8001` changes the host-side port only. Compose maps
`127.0.0.1:8001` on the Mac to port `8000` inside the app container. Cloudflare's
project-managed connector reaches the app over the Compose network by service
name, so its route remains `http://lookup:8000`.

## Reusable setup procedure

### 1. Delegate the domain and activate the zone

1. Register or obtain the domain/subdomain. In this setup,
   `addresslookup.dpdns.org` was registered through DigitalPlat.
2. Add the exact zone to the Cloudflare account.
3. Set the registrar's authoritative nameservers to the pair Cloudflare assigns.
   Preserve unrelated DNS records when making changes.
4. Wait until Cloudflare reports the zone Active. Confirm the authoritative SOA
   is served by a Cloudflare nameserver before using the domain for the app.

### 2. Create Cloudflare Access login and application

1. In Cloudflare Zero Trust, open **Integrations → Identity providers**.
2. Select **Add an identity provider → One-time PIN** and save it. A Cloudflare
   identity provider may also be listed; keep it only if you intend to offer it
   as another login option.
3. Open **Access controls → Applications → Create new application** and choose
   **Self-hosted**.
4. Set the hostname to exactly `addresslookup.dpdns.org`.
5. Leave browser-based RDP, SSH, and VNC disabled; this is an HTTP web app.
6. In Authentication, enable **One-time PIN**. If other login methods are also
   enabled, enforce PIN in the policy with **Require → Login Methods → One-time
   PIN**.
7. Add an **Allow** policy. Use **Include → Emails** and enter the exact email
   addresses to invite. Keep access restricted to the intended people; do not
   create a public bypass policy.
8. Save/create the application. Open its Edit page, expand **Additional
   settings**, and copy the **Application Audience (AUD) Tag**. It is a distinct
   value from the hostname and the team domain.

### 3. Create and connect the named Tunnel

1. In the Cloudflare dashboard, open **Networking → Tunnels → Create Tunnel**.
2. Name it `address-lookup` and choose the Docker connector instructions.
3. Run the Cloudflare-provided connector command locally to bring the new tunnel
   online and complete the dashboard setup. The command includes a sensitive
   connector token: do not paste it into chat, commit it, or save the whole
   command in a script or shell history.
4. The connector is online when the dashboard reports **Healthy**. The first
   Docker run may say the `cloudflare/cloudflared:latest` image is not local;
   Docker downloading the image is expected. Successful DNS, connectivity, and
   Cloudflare API pre-checks indicate the connector reached Cloudflare.

### 4. Add the published application route

1. In **Networking → Tunnels**, open `address-lookup` and select **Routes → Add
   route → Published application**.
2. Select the `addresslookup.dpdns.org` zone and configure the root hostname so
   the route summary is exactly `addresslookup.dpdns.org` (no `lookup.` prefix).
3. Set the service URL to `http://lookup:8000`.
4. Save the route. Cloudflare creates the DNS route for the hostname in the
   active zone. The Access application should already protect this exact
   hostname before publishing the route.

### 5. Configure this project locally

In the repository's ignored `.env` file, set the following. Replace placeholders
with values from your Cloudflare Zero Trust organization and Access application;
do not copy secrets into this runbook.

```dotenv
LOOKUP_WEB_PORT=8001
LOOKUP_CF_TEAM_DOMAIN=your-team.cloudflareaccess.com
LOOKUP_CF_AUDIENCE=the-access-application-aud-tag
LOOKUP_ALLOWED_EMAILS=owner@example.com,invitee@example.com
LOOKUP_PUBLIC_HOSTNAME=addresslookup.dpdns.org
LOOKUP_MAX_PARCELS_PER_NAME=100
```

The backend email allowlist and the Access **Allow** policy should contain the
same invited email addresses. The launcher sets Cloudflare authentication mode
when `--share` is used.

Save only the Tunnel connector token in
`secrets/cloudflare-tunnel-token`. Keep this file out of Git and set restrictive
permissions:

```bash
chmod 600 secrets/cloudflare-tunnel-token
```

### 6. Start and verify the shared app

1. Open Docker Desktop and wait for it to be ready.
2. If the standalone Cloudflare Docker command is still running, stop it with
   **Ctrl+C** before starting the project's connector. The project-managed
   connector must be used for the `lookup` Compose service address.
3. From the repository root, stop any existing local session and start shared
   mode:

   ```bash
   ./stop.sh
   ./start.sh --share
   ```

4. The launcher validates the sharing configuration, starts the app and worker,
   and starts the tunnel container with the saved token. It prints the public
   URL after the tunnel readiness check succeeds.
5. Visit `https://addresslookup.dpdns.org`, sign in with an invited email and
   confirm its One-time PIN arrives. Confirm an uninvited email is denied.
6. If the site does not load, inspect the app/worker/tunnel logs locally:

   ```bash
   docker compose logs -f lookup worker tunnel
   ```

The Mac and Docker must remain running for the app to be available. The
repository's launcher includes an idle-sleep guard during a running session, but
it cannot prevent power loss, shutdown, internet interruption, or all forms of
sleep.

## Secret handling

- Never put the Tunnel token in this document, source code, screenshots, or
  messages. If a token is exposed, rotate it in Cloudflare and update the local
  token file.
- Keep `.env` and `secrets/cloudflare-tunnel-token` out of Git. The token file
  should have mode `0600`.
- The AUD tag is used to validate Access-issued tokens. Store it only in local
  configuration; do not confuse it with the team domain or public hostname.

## References

- Project operations: [docs/OPERATIONS.md](OPERATIONS.md)
- Compose services and internal ports: [docker-compose.yml](../docker-compose.yml)
- Launcher: [start.sh](../start.sh)
- Cloudflare One-time PIN: <https://developers.cloudflare.com/cloudflare-one/integrations/identity-providers/one-time-pin/>
- Cloudflare self-hosted Access application: <https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/>
- Cloudflare Tunnel published routes: <https://developers.cloudflare.com/tunnel/concepts/routing/>
- Cloudflare AUD tag: <https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/>
