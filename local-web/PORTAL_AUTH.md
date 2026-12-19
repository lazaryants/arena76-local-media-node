# История развёртывания HTTPS-портала

> Актуальная инструкция для сотрудников: [руководство оператора](../docs/OPERATOR_GUIDE.md). Ниже — журнал последовательных обновлений действующего узла, не инструкция для новой установки.

## Flask session migration (stage 1)

Source: lazaryants/arena-rtmp-node commit 5f4ceb8afd62679e7ae54954f118dc7dc64c532e.
portal_access_control.py is the original app/access_control.py with only the
password length policy adapted (6–256 characters). templates/login.html is
adapted from app/templates/login.html. portal_auth.py uses the original
Flask signed-session, account revalidation and CSRF patterns with an nginx
auth_request adapter. Existing sport scopes remain enforced by the operator
API and root broker. This stage does not yet port Users, Audit UI,
multi-destination Restreams or Configuration.

Install dependencies if absent: sudo apt install python3-flask gunicorn
Run python3 -B -m unittest -v, then sudo bash deploy/enable-portal-sessions.sh.
The migration verifies each existing password interactively against its
existing SHA512-crypt hash and stores a Werkzeug hash. Passwords are unchanged.
Existing Basic auth files are kept as rollback copies but nginx no longer
uses them after migration. TLS certificate and port 8443 unchanged.
The Flask service is isolated, no sudo privileges. Signed session cookie
Secure/HttpOnly/SameSite=Lax; logout clears it. Nginx checks authentication
before forwarding API/HLS requests and verifies camera scope for previews.
Existing origin/action checks remain in operator API, plus CSRF for POST.
Login rate-limited per client by nginx. Sessions expire after 12 hours.
Current roles are fixed to three existing accounts. The admin user store
is read-only via systemd credentials until Users management is added.
Port 80 and SSH control remain fallback; no media processes restarted.
Rollback restores old portal on install failure; retained files require
inspection before retry. Full integration test in browser is required.

## Retry after automatic rollback
If the initial installer retained credentials and restored Basic auth, use
`sudo bash deploy/retry-portal-sessions.sh`. It checks existing root-only
files, verifies the auth socket as root and www-data, waits for the nginx
reload, prints HTTP status checks and verifies camera scopes and CSRF.
No password re-entry. On failure it logs the failing stage and attempts
rollback. Existing media services are untouched.

## Shared Monitoring and layout update
For the installed Flask portal, run tests then sudo bash deploy/update-portal-layout.sh.
All three accounts use the original Monitoring page. The Flask status proxy filters
camera data on the server and excludes global host metrics for sports accounts;
HLS and JPEG authorization allow only the user's cameras. Monitoring and Restreams
remember columns separately per account (admin 4, volleyball 3, curling 2 by default).
The existing Arena76 Remote layout and actions are unchanged. Only the auth service
and nginx reload are needed. The old port 80 monitor remains an intentionally
unrestricted LAN fallback until it is retired.

## Saved destinations
After the shared Monitoring upgrade, run tests and deploy/update-saved-destinations.sh.
Login redirects to Monitoring. Details start hidden on authenticated Monitoring
page entry; column preferences remain persisted. Each camera stores up to 16
named RTMP/RTMPS URLs in root-only profiles-N.json under operator-streams.
An existing runtime URL appears as a saved entry automatically. The single
runtime N.json remains the source of truth for the one operator relay per
camera; selection does not start a stream. Stop before editing, selecting
or deleting. Deleting the selected entry clears selection; other entries
remain saved. Full URLs are never returned by the API. Existing separate
admin destinations and Arena76 Remote are independent and unchanged.

## Standard HTTPS and saved URL access
Run tests, then deploy/update-portal-443.sh on the installed session portal.
The script checks that port 443 is free and identifies the existing HTTP
monitor nginx site, tests the new standard port before redirecting 80 and
8443, and backs up configuration. Existing TLS certificate and accounts
are preserved. Browser localStorage preferences are per origin and may
need to be set again. Publish URLs are visible in add/edit forms; an explicit
CSRF-protected profile_read request returns a single saved URL only to
authorized camera users. The periodic status list still omits URL secrets.
The old 8089 service is disabled only if no independent admin destinations
exist and their units are stopped and disabled; no config is deleted.

The 443 migration retries transient read-only HTTPS requests and prints
their status without printing keys or cookies. The operator broker uses
shared locks for list, remote_list and profile_read and exclusive locks
for changes, with a bounded wait. This avoids contention between simultaneous
status polls while preserving serialization of writes and start/stop.

## Users and observer mode (installed 443 portal)
Run tests then deploy/update-portal-users.sh. Existing password hashes
are copied from the initial root-only database into the Flask service's
private StateDirectory (0700; users.json 0600). The original is kept for
rollback. The writable database is now /var/lib/arena76-portal-auth/users.json;
include it in backups. The three stable camera scopes remain unchanged.
Users lets admin edit each login and reset its password; empty password
keeps the old hash. Aliases are unique and viewer is reserved. No account
creation, scope reassignment or deletion is implemented in this stage.
Old sessions must sign in again on migration; a rename/password change
invalidates that account's previous session revision. Audit of account
changes goes to journalctl -u arena76-portal-auth (no hashes/passwords).
The observer button starts a signed read-only viewer session without a
password. It can see all eight previews/HLS and direct/VPS relay state.
It cannot read recipient names/URLs or invoke control actions, enforced
by Flask, nginx authorization, operator API and broker. Remain LAN-only.
The original credential-based install and migration scripts describe
previous deployment stages; this upgrade targets the working 443 portal.

## Relay diagnostics
On the installed Users/observer portal, run tests and deploy/update-portal-diagnostics.sh.
The login CSRF token remains available during anonymous status checks.
Operators and admin can request recent relay diagnostics for permitted cameras;
observer cannot. The broker returns fixed event categories and counters only,
not raw journal messages. Recent events can include earlier attempts; the
output error category is not proof of a bad key or particular network issue.
New worker error categories appear after the next normal relay start.
No media services are restarted by the upgrade. Configuration of encoder
bitrate and audio modes is not part of this update.

## Encoder Configuration
After the diagnostics update, run tests and deploy/update-portal-encoding.sh.
The admin-only Configuration page saves integer bitrates 2500–8000 kbps
in 500 kbps steps in /etc/arena76/encoding/bitrates.json, one setting per
camera. Group save is atomic; it does not restart a service. The new
local NVENC worker scripts read their value only on startup. The explicit
Apply button confirms disruption and requests try-restart of one fixed,
currently running encoder. Other encoders are not restarted. The current
invocation's startup marker confirms the bitrate requested at startup;
older processes without the marker are shown as unconfirmed. Audio and
network overhead are not included in the estimate. Cameras and NVR
configuration are untouched. Installer refuses unreviewed local worker
differences. It tests pipeline construction and roles without restarting
media. Audio mode remains unchanged in this update.

### Apply readiness correction
On the installed Configuration portal run tests then deploy/fix-encoding-apply.sh.
A missing or empty systemctl Job property is treated like Job=0, but a
nonempty nonzero job is rejected. The UI uses the same server-side readiness
flag. try-restart uses --job-mode=fail to avoid replacing conflicting jobs.
The patch verifies status through the broker without applying any settings.

## Restream audio modes
On the installed Configuration portal run tests then deploy/update-portal-audio.sh.
Each saved destination may have audio_mode auto, source, silent, none.
Legacy records without a mode retain Source; new forms default to Auto.
Selection copies the mode into the existing runtime credential. Stop a relay
before editing the mode. Auto checks the local MediaMTX H.264 path metadata
on each startup and selects original AAC if present, otherwise synthesizes
silent stereo AAC at 48 kHz (encoder target 128 kbps). Unavailable metadata
is not interpreted as absence of audio. Source requires AAC; Silent and
None skip the original audio stream. No video transcoding. Audio is chosen
on startup, not switched dynamically during a running relay. The installer
checks the AAC encoder, creates a short silent AAC stream to fakesink and
constructs all three pipeline variants before installing; no encoder or
relay restart, no change to legacy remote relays or camera configurations.
External RTMP and audio/video synchronization require a real stream test.

## Audit
On the installed audio portal run tests then deploy/update-portal-audit.sh.
The admin-only Audit view reads the last 500 structured events from the
previous seven days in journald. New login/logout, successful user edits,
and validated control requests with accepted/rejected/unconfirmed outcomes
are recorded. Login failures are anonymous. Historical unstructured logs
are not imported. The actor alias is supplied by nginx from authenticated
Flask identity; the stable role still controls permissions. No raw request,
RTMP URL, recipient name, password, hash, cookie, CSRF token, or raw error
is included. Read-only polling is not logged. Accepted means a command was
accepted, not that video delivery was confirmed. History is subject to
journald retention and is not a tamper-proof compliance log. The installer
checks an actual observer login event, without touching media.

### Gunicorn 25.1.0 readiness fix
The Ubuntu 26.04 host runs Gunicorn 25.1.0, where optional control socket
startup may fail under ProtectSystem=strict and intermittently prevent
worker startup (upstream discussion #3509). The unit uses --no-control-socket;
the HTTP Unix socket and sandbox are unchanged. The Audit migration checks
real HTTP responses from both Unix sockets before reloading nginx, and
retries transport failures on read-only HTTPS probes. The corrected unit
is intentionally retained if Audit code rolls back. The previous unit is
in the backup. The migration checks support for the option before changes;
older Gunicorn versions need a compatible unit for fresh installs.

## Themed operator confirmation dialogs

On the installed operator portal, pull the verified working branch and run
`sudo bash deploy/update-portal-dialogs.sh`. This replaces only operator.js
and operator.css with backup and verification; no daemon or relay restart.
Start/Stop, profile deletion and remote actions use theme-aware HTML dialogs
with Cancel/Escape. A changed selected recipient cancels a pending start.

## Relay lifecycle correction

A prolonged external RTMP test on 2026-12-18 revealed five process aborts
across two operator relays. The GStreamer pipeline was still PLAYING when
Python released its references; abort messages could mask the original failure.
The worker now logs the same fixed, redacted failure categories before cleanup,
explicitly transitions to NULL in a finally block, and handles SIGTERM as a
stop request. The cause of the original stream interruptions is not established;
this patch does not claim to eliminate network/source/mux errors or all native
GStreamer failures. Restart-on-failure, timeouts, video/audio pipeline and
configuration remain unchanged.

Run `sudo bash deploy/update-relay-cleanup.sh` on the matching installed portal.
It tests lifecycle logic and constructs each actual GStreamer audio variant
without connecting to any source or receiver, backs up the installed worker
and replaces only that file. No active service is restarted; the change takes
effect on the next normal relay start. Repeat the external RTMP endurance test
and inspect the fixed failure category if a relay restarts.


## Optional public portal hostnames (Arena76)

The default deployment remains LAN-only. For the Arena76 dual-provider setup,
opt in to `deploy/enable-public-portal.sh` after obtaining a trusted certificate
named `arena76-studio` for exactly the required hostnames:
`studio.arena76.top`, `lstudio.arena76.top`, `vstudio.arena76.top`. The latter
two are explicitly available over public HTTPS after separately configuring
the relevant router. The former, and direct IP access with the existing
private CA, retain the LAN ACL. The public names use identical auth_request,
CSRF, role/scope and rate-limit rules; viewer remains passwordless and
therefore the eight camera previews and HLS are intentionally public after
viewer login. Confirm site privacy and upstream capacity before forwarding.
Never expose the internal broker, MediaMTX API, RTSP/HLS backend or monitoring
backend ports. Forward only TCP 80/443 when ready. HTTP redirects to HTTPS;
unknown hosts are not served by the portal's HTTPS virtual hosts.

The installer compares the installed files to the tested LAN release, backs
up existing configs and restarts only the restricted operator API and reloads
nginx. It checks TLS, redirects, and anonymous denial locally; it does not
modify router configuration, DNS, credentials, or running media services.
Run the full unit suite before deploying and verify observer and authenticated
operators in a browser before opening firewall ports. Manual DNS-01 Certbot
certificates need manual renewal or an authenticated DNS API hook, followed
by nginx reload. Do not rerun historical portal migrations over the generated
public configuration. Future updates must preserve this explicit opt-in.
