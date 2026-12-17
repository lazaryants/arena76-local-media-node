# Arena76 Local — read-only web preview (0.1)

Development prototype, not an installer and not a production web server.
No changes to MediaMTX, GStreamer, systemd units, VPN routes or publishing targets.
Uses Python standard library only. Reuses the monitoring stylesheet, theme picker,
favicon and three background images from arena-rtmp-node.
Only reads local JPEGs, systemd ActiveState and MediaMTX path readiness.
Local online does not confirm delivery to the VPS.
No credentials, live playback, editing, authentication or restream control yet.

Run from a separate checkout with a non-root account that can read existing JPEGs:
```bash
python3 local-web/server.py --port 8088
```
Bound to 127.0.0.1 only. For remote viewing, use an SSH local port forward
from the browser machine (the remote target is 127.0.0.1:8088).
Do not expose it through nginx, OpenWrt or a public port; it has no authentication.
Ctrl+C stops only this development server. Do not change production permissions
or start existing services to make this prototype work.
