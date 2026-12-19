#!/usr/bin/env python3
"""SSH-only, token-authorized control of the sixteen external services."""
import hmac
import json
import mimetypes
import os
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit

import server

PORT = 8089
HOST = f"127.0.0.1:{PORT}"
ORIGIN = f"http://{HOST}"
DESTINATION = "arena76-remote"
RELAY_UNITS = {i: server.relay_unit(path) for i, path, _, _ in server.CAMERAS}
JPEG_UNITS = {i: server.upload_unit(i) for i, _, _, _ in server.CAMERAS}
TARGETS = {"relay": RELAY_UNITS, "jpeg": JPEG_UNITS}
ACTIONS = frozenset(("start", "stop", "enable", "disable"))
ASSETS = server.ASSETS - {"index.html", "local.js"}
ACTION_LOCK = threading.Lock()


def command_for(payload):
    if not isinstance(payload, dict) or set(payload) != {"destination", "target", "camera", "action"}:
        raise ValueError("Invalid request")
    camera, action, target = payload["camera"], payload["action"], payload["target"]
    if (payload["destination"] != DESTINATION or not isinstance(target, str)
            or target not in TARGETS or not isinstance(action, str) or action not in ACTIONS):
        raise ValueError("Invalid request")
    units = TARGETS[target]
    if type(camera) is int and camera in units:
        selected = [units[camera]]
    elif camera == "all" and action in ("start", "stop"):
        selected = [units[i] for i in sorted(units)]
    else:
        raise ValueError("Invalid request")
    # No --now: enable/disable affect boot configuration only.
    options = ["--no-block"] if action in ("start", "stop") else []
    return ["/usr/bin/sudo", "-n", "/usr/bin/systemctl", *options, action, *selected]


def submit_action(payload):
    command = command_for(payload)
    with ACTION_LOCK:
        try:
            result = subprocess.run(command, capture_output=True, timeout=6, check=False)
            accepted = result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            accepted = False
        # No token, command output, protected URL or user-supplied string in logs.
        print(f"Restream action target={payload['target']} camera={payload['camera']} action={payload['action']} accepted={accepted}",
              flush=True)
        return accepted

    
def destination_request(payload):
    try:
        r = subprocess.run(
            ["/usr/bin/sudo","-n","/usr/local/lib/arena76-destination/destination_admin.py"],
            input=json.dumps(payload),capture_output=True,text=True,timeout=12,check=False)
        if r.returncode == 0:
            result=json.loads(r.stdout)
            if isinstance(result,dict) and type(result.get("ok")) is bool:
                return result
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return {"ok":False,"error":"Destination broker unavailable or request not confirmed"}


class ControlHandler(server.Handler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def allowed_host(self):
        return (self.headers.get_all("Host") == [HOST]
                and self.headers.get("Sec-Fetch-Site") != "cross-site")

    def json_response(self, status, body):
        return self.send_data(status, json.dumps(body).encode(), "application/json")

    def do_GET(self):
        if not self.allowed_host():
            return self.json_response(403, {"error": "Forbidden"})
        path = urlsplit(self.path).path
        if path == "/api/restreams":
            return self.json_response(200, server.restream_snapshot(control=True))
        if path == "/api/destinations":
            auth = self.headers.get_all("Authorization") or []
            if len(auth)!=1 or not hmac.compare_digest(auth[0].encode("utf-8"), b"Bearer "+self.server.control_token):
                return self.json_response(401, {"error":"Invalid token"})
            result = destination_request({"op":"list"})
            return self.json_response(200 if result["ok"] else 503,result)
        name = "restreams.html" if path in ("/", "/restreams") else path.removeprefix("/")
        if name in ASSETS:
            try:
                data = (server.STATIC / name).read_bytes()
                mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
                if mime.startswith("text/") or name.endswith(".js"):
                    mime += "; charset=utf-8"
                return self.send_data(200, data, mime)
            except OSError:
                pass
        return self.json_response(404, {"error": "Not found"})

    def do_POST(self):
        if not self.allowed_host() or self.headers.get_all("Origin") != [ORIGIN]:
            return self.json_response(403, {"error": "Forbidden"})
        if self.path not in ("/api/relay/action", "/api/control/unlock", "/api/destinations"):
            return self.json_response(404, {"error": "Not found"})
        auth = self.headers.get_all("Authorization") or []
        expected = b"Bearer " + self.server.control_token
        if len(auth) != 1 or not hmac.compare_digest(auth[0].encode("utf-8"), expected):
            return self.json_response(401, {"error": "Invalid token"})
        if (self.headers.get_all("Content-Type") != ["application/json"]
                or self.headers.get("Transfer-Encoding") is not None):
            return self.json_response(415, {"error": "JSON required"})
        try:
            lengths = self.headers.get_all("Content-Length") or []
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                raise ValueError("Length")
            size = int(lengths[0])
            if not 0 < size <= (8192 if self.path == "/api/destinations" else 512):
                raise ValueError("Length")
            payload = json.loads(self.rfile.read(size))
            if self.path == "/api/control/unlock":
                if payload != {}:
                    raise ValueError("Invalid request")
            elif self.path == "/api/relay/action":
                command_for(payload)
            elif not isinstance(payload,dict) or payload.get("op") not in ("create","edit","delete","action"):
                raise ValueError("Invalid destination request")
        except (OSError, ValueError, TypeError, RecursionError):
            return self.json_response(400, {"error": "Invalid request"})
        if self.path == "/api/control/unlock":
            return self.json_response(200, {"authenticated": True})
        if self.path == "/api/destinations":
            result=destination_request(payload)
            return self.json_response(200 if result["ok"] else 409,result)
        if submit_action(payload):
            return self.json_response(202, {"accepted": True})
        return self.json_response(503, {"error": "Request not confirmed; check state"})


def main():
    credential = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "control-token"
    token = credential.read_bytes().strip()
    if len(token) < 40 or not token.isascii():
        raise RuntimeError("Invalid control credential")
    with server.ThreadingHTTPServer(("127.0.0.1", PORT), ControlHandler) as httpd:
        httpd.control_token = token
        print("Arena76 Restream control: loopback port 8089 only", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
