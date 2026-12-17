# Arena76 Local — read-only LAN monitor (0.3)

Eight camera cards, JPEG previews, four existing themes, and on-demand HLS.
The existing MediaMTX browser player provides playback controls, initially
muted, fullscreen and its own stream reconnect logic. Returning to Preview
removes the iframe and resumes JPEG polling. Reconnect reloads a player
manually; an upstream error page is also retried. HLS depends on the browser's
support for the source codec (currently H.265 on the existing cameras).
No additional encoder, npm/CDN dependency or MediaMTX configuration change.

0.3 adds source/worker/preview status separation, worker restart counts,
reported codecs and dimensions (when available), sampled inbound bitrate,
CPU load averages, RAM, NVIDIA utilization/temperature/VRAM and enp4s0 traffic.
Rates require two successful snapshots and are not destination-specific.
All Live / All Preview are convenience actions; HTTP/1.1 connection limits
may still prevent simultaneous playback of eight cameras. HTTPS is deferred.
The Arena host was updated to MediaMTX 1.22.1 on 2026-12-17; the original
H.265 DTS error on volleyball6 and curling2 no longer prevented playback.
The remote VPS delivery status remains unverified.

The Python standard-library backend listens only on 127.0.0.1:8088, reads
existing JPEGs, systemd ActiveState and MediaMTX path readiness, and handles
GET/HEAD. Local online does not confirm delivery to the VPS or successful
browser playback. No credentials, editing or restream control.

## LAN deployment on arena76-local

The checkout is /opt/arena76-local-web on branch dev/local-web. Verify there
are no uncommitted local changes before pulling. Run tests before deploying:

```sh
cd /opt/arena76-local-web/local-web
python3 -B -m unittest -v
# Optional, if Node.js is already installed:
node --check static/local.js
```

The deploy directory contains the LAN-only nginx virtual host and persistent
systemd unit. Back up /etc/nginx/sites-available/studio.arena76.top before
replacing it. Validate with nginx -t before reloading. The HLS locations
forward only the eight camera path prefixes to the existing port 8888,
preserving original paths and relative playlist URLs. The backend remains
on port 8088 and is not exposed directly.

Install the unit as /etc/systemd/system/arena76-local-web.service, run
systemctl daemon-reload, stop only the old arena76-local-web-test.service
(to release port 8088), and enable/start arena76-local-web.service.
No restart of MediaMTX or GStreamer workers is needed. Confirm the new unit
and curl http://192.168.1.205/ before opening the monitor. HLS is loaded only
when Live is selected; try one camera first.

Access http://192.168.1.205/ or http://studio.arena76.top/ when the client
resolves the domain locally. The site is HTTP only, with LAN IP restrictions,
not authenticated. Keep external router forwards disabled. Do not expose the
site publicly. HTTPS, authentication and external access are deferred.
Existing direct MediaMTX listeners are not changed by this deployment.

Development without nginx (JPEG/status only):
```sh
python3 local-web/server.py --port 8088
```
Use an SSH local port forward for access to this backend. HLS requires the
nginx routes described above.
