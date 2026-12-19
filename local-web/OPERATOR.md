# Operator portal 0.6 (LAN) — исторический этап

> **Для текущего портала используйте [руководство оператора](../docs/OPERATOR_GUIDE.md).** Ниже сохранён ранний этап Basic Auth / 8443, уже заменённый сессиями Flask и стандартным HTTPS. Для администратора: [история миграций](PORTAL_AUTH.md).

Install after the 0.5.2 destination worker and admin broker:
    sudo bash deploy/install-operator.sh

Browser URL: https://192.168.1.205:8443/ or https://studio.arena76.top:8443/
Logins volleyball and curling; choose different passwords of at least six
characters. No uppercase or special-character requirement. LAN-only accounts.
Volleyball manages cameras 1–6; curling manages cameras 7–8. Both API and
root broker enforce this mapping. Password hashes are stored in
/etc/nginx/arena76-operator.htpasswd. Never forward 8443 publicly. Use a stronger password for any
future remote access. HTTP Basic authentication is protected by HTTPS.
Use a private browser window; close all private windows to clear its
authentication cache.

The certificate is signed by a local CA. Importing the CA on managed
workstations is optional; the browser may instead offer an exception
for this exact site. Verify the server certificate SHA256 fingerprint
against the trusted server output first. Browser policy may prevent
exceptions. Never distribute private keys. Public CA certificate:
 /home/lazaryants/arena76-operator-ca.crt
Certificate renewal and password changes are manual. Initial installer
is not idempotent. If a step fails, inspect output before retrying.

Each account sees only its own six or two camera cards, independent of
administrator destinations. The separate existing HTTP Monitoring page remains
read-only and shows all cameras to the LAN. The sports broadcast manager obtains full
publish URLs from VK (or another RTMP/RTMPS platform), pastes each URL
into the corresponding card and saves it. The stored URL is never
returned through API or printed to logs. Stop before replacement.
Select configured cards and start/stop the group. No autostart.
An operator manages only the corresponding arena-operator-stream@ instances
and config files under root-only /etc/arena76/operator-streams. They cannot edit the
administrator's destinations, old VPS, encoders or MediaMTX.
The same installed universal worker is reused with another systemd
template and credential directory; no additional encoding. The admin
Restreams page remains unchanged and does not list the operator slots.
The operator page shows RTMP sender rate, not remote playback.
Creating/starting public events in VK remains the manager's task.

The API is a Unix socket accessible to the nginx www-data group.
Nginx authenticates and overwrites the operator identity header,
does not forward Authorization to the API, and checks are applied
to Origin and action header on POST. The root broker is invoked
by an exact no-arguments sudo rule, accepts fixed JSON operations
list/save/start/stop and strictly limits service names. URL is data,
never a shell argument. Operator can choose an RTMP/RTMPS recipient;
grant access only to trusted broadcast staff. Audit:
 journalctl -u arena76-operator
No operator relay starts during installation.


## Unified portal upgrade

For installed 0.6 with volleyball/curling accounts, run tests then
sudo bash deploy/update-unified-portal.sh. The updater prompts for a distinct
admin password, preserves operator passwords and TLS certificate, and backs
up the portal. All accounts use the same HTTPS URL. Admin sees all eight
operator streams, individual/group controls, a full Monitoring page and
Arena76 Remote (relay and JPEG start/stop and individual autostart).
Operator cards now include individual Start and Stop. Their Monitoring
tab shows their own preview cards without controls. Full detailed Monitoring
and HLS on HTTPS are admin-only. Existing HTTP/SSH services remain as fallback;
HTTP monitoring is still LAN-readable. The SSH control site retains arbitrary
additional destination CRUD. No media service restarts.

Fresh installations now prompt for all three accounts and install the unified portal directly. All pages share the existing theme picker and four themes. The simplified Monitoring view shows local H.264 readiness and JPEG previews; full HLS and host metrics are reserved for admin. Existing port 80 is intentionally not disabled by this upgrade.
