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
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = {"index.html", "style.css", "theme.js", "local.js", "favicon.svg",
          "curling-two-sheets.webp", "padel-green-court.webp", "sand-waves-v2.webp",
          "restreams.html", "restreams.js"}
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


def relay_unit(path):
    kind = "volleyball" if path.startswith("volleyball") else "curling"
    return f"arena-{kind}-vps@{path.removeprefix(kind)}.service"


def upload_unit(camera_id):
    return f"arena-preview-vps@{camera_id}.service"


def service_states():
    try:
        result = subprocess.run(
            ["systemctl", "--no-pager", "show",
             "--property=Id,ActiveState,SubState,NRestarts,MainPID,ActiveEnterTimestampMonotonic,UnitFileState",
             "--", "mediamtx.service", *[row[3] for row in CAMERAS],
             *[relay_unit(row[1]) for row in CAMERAS],
             *[upload_unit(row[0]) for row in CAMERAS]],
            capture_output=True, text=True, timeout=3, check=False,
        )
        records = {}
        for block in result.stdout.split("\n\n"):
            fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            if fields.get("Id"):
                records[fields["Id"]] = {"state": fields.get("ActiveState", "unknown"),
                                         "substate": fields.get("SubState", "unknown"),
                                         "restarts": counter(fields.get("NRestarts")),
                                         "pid": counter(fields.get("MainPID")) or None,
                                         "active_since": counter(fields.get("ActiveEnterTimestampMonotonic")) or None,
                                         "enabled": fields.get("UnitFileState", "unknown")}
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


def parse_encoder_sessions(output):
    """Parse the observed nvidia-smi encodersessions table; latest complete row per session."""
    latest = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) != 8 or not all(p.isdecimal() for p in parts[:3]):
            continue
        gpu, session, pid, codec, width, height, fps, latency = parts
        if codec not in ("H.264", "H.265", "AV1"):
            continue
        values = [counter(v) for v in (width, height, fps, latency)]
        if any(v is None for v in values) or not all(values[:2]) or int(pid) <= 0:
            continue
        latest[(int(gpu), int(session))] = {
            "pid": int(pid), "codec": codec, "resolution": values[:2],
            "fps": values[2], "latency_ms": round(values[3] / 1000, 3),
        }
    by_pid = {}
    for row in latest.values():
        by_pid.setdefault(row["pid"], []).append(row)
    # Do not guess which session belongs to a camera if a process has several.
    return {pid: rows[0] for pid, rows in by_pid.items() if len(rows) == 1}


def encoder_sessions():
    """This nvidia-smi subcommand streams output on the production driver."""
    output = ""
    try:
        result = subprocess.run(
            ["/usr/bin/nvidia-smi", "encodersessions"],
            capture_output=True, text=True, timeout=2.5, check=False,
        )
        if result.returncode == 0:
            output = result.stdout
    except subprocess.TimeoutExpired as exc:
        # Timeout is expected on drivers which continuously print samples.
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        pass
    # Ignore an incomplete final line if the process was stopped mid-write.
    if output and not output.endswith("\n"):
        output = output.rpartition("\n")[0]
    return parse_encoder_sessions(output)


def service_info(states, unit, now):
    row = states.get(unit, {})
    started = row.get("active_since")
    active = row.get("state") == "active"
    return {
        "state": row.get("state", "unknown"),
        "substate": row.get("substate", "unknown"),
        "enabled": row.get("enabled", "unknown"),
        "restarts": row.get("restarts"),
        "pid": row.get("pid") if active else None,
        "uptime": round(now - started / 1e6) if active and started
                  and 0 < started / 1e6 <= now else None,
    }


def snapshot(root):
    # Independent, bounded probes: avoid serial waits on the GPU and systemd.
    with ThreadPoolExecutor(max_workers=4) as pool:
        state_future = pool.submit(service_states)
        host_future = pool.submit(host_metrics)
        nvenc_future = pool.submit(encoder_sessions)
        paths = source_states()
        sampled = time.monotonic()
        states = state_future.result()
        host = host_future.result()
        nvenc = nvenc_future.result()
    cameras = []
    for i, path, label, unit in CAMERAS:
        source = (paths or {}).get(path, {})
        encoded = (paths or {}).get(path + "-h264", {})
        local = service_info(states, unit, sampled)
        ready = None if paths is None else encoded.get("ready") is True
        cameras.append({
            "id": i, "path": path, "name": label,
            "source_ready": None if paths is None else source.get("ready") is True,
            "worker": local["state"], "worker_substate": local["substate"],
            "restarts": local["restarts"], **path_metrics(source),
            "encoder": local,
            "h264": {"path": path + "-h264", "ready": ready, **path_metrics(encoded)},
            "nvenc": nvenc.get(local["pid"]) if ready is True else None,
            "relay": service_info(states, relay_unit(path), sampled),
            "uploader": service_info(states, upload_unit(i), sampled),
            "preview_age": preview_age(root, i, time.time()),
        })
    return {
        "version": "0.5.0",
        "mediamtx": states.get("mediamtx.service", {}).get("state", "unknown"),
        "sample_time": sampled, "host": host,
        "api_available": paths is not None, "cameras": cameras,
    }


def restream_snapshot(control=False):
    # Restreams does not need GPU sampling or access to protected RTMP URLs.
    states = service_states()
    paths = source_states()
    now = time.monotonic()
    cameras = []
    for i, path, label, unit in CAMERAS:
        cameras.append({
            "id": i, "name": label,
            "local_ready": None if paths is None else
                (paths.get(path + "-h264", {}).get("ready") is True),
            "relay": service_info(states, relay_unit(path), now),
            "uploader": service_info(states, upload_unit(i), now),
        })
    return {"version": "0.5.0", "control": control,
            "destinations": [{"id": "arena76-remote", "name": "Arena76 Remote",
                              "host": "rtmp.arena76.top", "protocol": "RTMP",
                              "cameras": cameras}]}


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
        if path == "/api/restreams":
            return self.send_data(200, json.dumps(restream_snapshot()).encode(), "application/json")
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
        name = "index.html" if path == "/" else "restreams.html" if path == "/restreams" else path.removeprefix("/")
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
