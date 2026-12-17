# Arena76 Local — read-only LAN monitor (0.4)

Eight camera cards, JPEG previews, four existing themes, and on-demand HLS.
The existing MediaMTX browser player provides playback controls, initially
muted, fullscreen and its own stream reconnect logic. Returning to Preview
removes the iframe and resumes JPEG polling. Reconnect reloads a player
manually; an upstream error page is also retried. HLS defaults to the local H.264 path; choose H.265 per camera or use the global codec buttons. Codec selection in preview mode does not open video. Switching an active player replaces only that iframe. No additional encoder, npm/CDN dependency or MediaMTX configuration change.

0.3 adds source/worker/preview status separation, worker restart counts,
reported codecs and dimensions (when available), sampled inbound bitrate,
CPU load averages, RAM, NVIDIA utilization/temperature/VRAM and enp4s0 traffic.
Rates require two successful snapshots and are not destination-specific.
All Live / All Preview are convenience actions; HTTP/1.1 connection limits
may still prevent simultaneous playback of eight cameras. HTTPS is deferred.
The Arena host was updated to MediaMTX 1.22.1 on 2026-12-17; the original
H.265 DTS error on volleyball6 and curling2 no longer prevented playback.
0.4 adds local H.264 readiness and inbound rate, systemd state/restarts for the independent VPS relay and JPEG uploader, encoder uptime, and bounded NVENC session sampling matched by encoder MainPID. Zero FPS is distinct from unavailable data. Local H.264 rate is measured at MediaMTX ingress and is not external delivery. Remote VPS receipt and successful individual JPEG PUTs remain unverified by this interface.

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
forward only the sixteen allowlisted camera path prefixes (H.265 and -h264) to the existing port 8888,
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

## Updating an existing 0.3 installation

Pull dev/local-web with --ff-only, run the local-web unittest suite, back up the active nginx site, then install only the revised nginx site file. Test nginx -t before reloading. Restart only arena76-local-web.service. No worker or MediaMTX restart. Verify /api/status (version 0.4), one H.264 and one H.265 player, and all service statuses. Encoder session data may be unavailable if nvidia-smi does not return complete rows under the web service account. Do not broaden service privileges solely to show telemetry. All Live may still encounter the HTTP/1.1 browser connection limit; All Preview releases players.
