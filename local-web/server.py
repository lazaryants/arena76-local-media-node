#!/usr/bin/env python3
"""Read-only local development monitor. Never expose this directly to a network."""
import argparse
import json
import mimetypes
import math
import os
import re
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = {"index.html", "style.css", "theme.js", "local.js", "favicon.svg",
          "curling-two-sheets.webp", "padel-green-court.webp", "sand-waves-v2.webp"}
CAMERAS = [
    (i, f"volleyball{i}", f"Volleyball {i}", f"arena-volleyball@{i}.service")
    for i in range(1, 7)
] + [
    (i+6, f"curling{i}", f"Curling {i}", f"arena-curling@{i}.service")
    for i in range(1, 3)
]
OPENER = build_opener(ProxyHandler({}))


def preview_age(root, camera_id, now):
    try:
        p = root / f"place{camera_id}.jpg"
        st = p.stat()
        if not p.is_file() or st.st_size <= 0 or st.st_size > 512 * 1024:
            return None
        return round(max(0, now - st.st_mtime), 1)
    except OSError:
        return None


def service_states():
    try:
        result = subprocess.run(
            ["systemctl", "show", "--property=Id,ActiveState,SubState,NRestarts",
             "--", "mediamtx.service", *[row[3] for row in CAMERAS]],
            capture_output=True, text=True, timeout=3, check=False,
        )
        records = {}
        for block in result.stdout.split("\n\n"):
            fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            if fields.get("Id"):
                records[fields["Id"]] = {"state": fields.get("ActiveState", "unknown"),
                                         "substate": fields.get("SubState", "unknown"),
                                         "restarts": counter(fields.get("NRestarts"))}
        return records
    except (OSError, subprocess.SubprocessError):
        return {}


def source_states():
    try:
        with OPENER.open("http://127.0.0.1:9997/v3/paths/list?itemsPerPage=100", timeout=2) as res:
            data = json.loads(res.read(1024 * 1024))
        return {item["name"]: item
                for item in data["items"] if isinstance(item, dict) and "name" in item}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def counter(value):
    try:
        result = int(value)
        return result if result >= 0 else None
    except (ValueError, TypeError):
        return None


def path_metrics(item):
    if not isinstance(item, dict):
        item = {}
    tracks = item.get("tracks")
    resolution = None
    for track in item.get("tracks2") or []:
        if not isinstance(track, dict):
            continue
        props = track.get("codecProps") or {}
        if not isinstance(props, dict):
            continue
        width, height = counter(props.get("width")), counter(props.get("height"))
        if width and height:
            resolution = [width, height]
            break
    return {
        "resolution": resolution,
        "tracks": [t for t in tracks if isinstance(t, str)] if isinstance(tracks, list) else [],
        "inbound_bytes": counter(item.get("inboundBytes", item.get("bytesReceived"))),
        "outbound_bytes": counter(item.get("outboundBytes", item.get("bytesSent"))),
        "ready_time": item.get("readyTime") or item.get("onlineTime"),
    }


def host_metrics():
    result = {"cpu_threads": os.cpu_count(), "load": None, "ram_total": None,
              "ram_available": None, "gpu": None, "network": None}
    try:
        result["load"] = list(os.getloadavg())
    except OSError:
        pass
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        result["ram_total"] = int(fields["MemTotal"].split()[0]) * 1024
        result["ram_available"] = int(fields["MemAvailable"].split()[0]) * 1024
    except (OSError, ValueError, KeyError):
        pass
    try:
        net = Path("/sys/class/net/enp4s0/statistics")
        result["network"] = {"interface": "enp4s0",
                             "rx_bytes": int((net / "rx_bytes").read_text()),
                             "tx_bytes": int((net / "tx_bytes").read_text())}
    except (OSError, ValueError):
        pass
    try:
        query = subprocess.run(
            ["/usr/bin/nvidia-smi", "--query-gpu=name,utilization.gpu,utilization.encoder,utilization.decoder,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=1.5, check=True)
        columns = [v.strip() for v in query.stdout.splitlines()[0].split(",")]
        if len(columns) == 7:
            def number(value):
                try:
                    n = float(value)
                    return n if math.isfinite(n) and n >= 0 else None
                except ValueError:
                    return None
            result["gpu"] = dict(zip(("name", "gpu", "encoder", "decoder", "memory_used",
                                      "memory_total", "temperature"), [columns[0], *map(number, columns[1:])]))
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    return result


def snapshot(root):
    paths = source_states()
    sampled = time.monotonic()
    states = service_states()
    return {
        "mediamtx": states.get("mediamtx.service", {}).get("state", "unknown"),
        "sample_time": sampled,
        "host": host_metrics(),
        "api_available": paths is not None,
        "cameras": [
            {"id": i, "path": path, "name": label,
             "source_ready": None if paths is None else paths.get(path, {}).get("ready") is True,
             "worker": states.get(unit, {}).get("state", "unknown"),
             "worker_substate": states.get(unit, {}).get("substate", "unknown"),
             "restarts": states.get(unit, {}).get("restarts"),
             **path_metrics((paths or {}).get(path)),
             "preview_age": preview_age(root, i, time.time())}
            for i, path, label, unit in CAMERAS
        ],
    }


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        try:
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        # Restrict Host to loopback to prevent browser DNS-rebinding access.
        if self.headers.get("Host", "") not in {
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
            "127.0.0.1", "localhost",
        }:
            return self.send_data(403, b"Forbidden", "text/plain")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.send_data(403, b"Forbidden", "text/plain")
        path = urlsplit(self.path).path
        if path == "/api/status":
            return self.send_data(200, json.dumps(snapshot(self.server.preview_root)).encode(), "application/json")
        match = re.fullmatch(r"/preview/([1-8])\.jpg", path)
        if match:
            p = self.server.preview_root / f"place{match.group(1)}.jpg"
            try:
                with p.open("rb") as f:
                    data = f.read(512 * 1024 + 1)
                if data.startswith(b"\xff\xd8") and len(data) <= 512 * 1024:
                    return self.send_data(200, data, "image/jpeg")
            except OSError:
                pass
            return self.send_data(404, b"Preview unavailable", "text/plain")
        name = "index.html" if path == "/" else path.removeprefix("/")
        if name in ASSETS:
            try:
                data = (STATIC / name).read_bytes()
                mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
                if mime.startswith("text/") or name.endswith(".js"):
                    mime += "; charset=utf-8"
                return self.send_data(200, data, mime)
            except OSError:
                pass
        self.send_data(404, b"Not found", "text/plain")

    def log_message(self, fmt, *args):
        # Periodic polling should not flood the journal.
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--preview-dir", type=Path, default=Path("/var/lib/arena-stream/previews"))
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.preview_root = args.preview_dir
        print(f"Arena76 Local: http://127.0.0.1:{server.server_port} (development, read-only)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
