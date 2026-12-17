#!/usr/bin/env python3
"""JSON API reachable exclusively through nginx's authenticated Unix socket."""
import json
import os
import re
import socketserver
import subprocess
from http.server import BaseHTTPRequestHandler

SOCKET = "/run/arena76-operator/api.sock"
ORIGINS = {"https://studio.arena76.top:8443", "https://192.168.1.205:8443"}
BROKER = "/usr/local/lib/arena76-destination/operator_broker.py"
ROLES = {"volleyball": frozenset(range(1,7)), "curling": frozenset((7,8))}


def broker(payload):
    try:
        r = subprocess.run(["/usr/bin/sudo", "-n", BROKER], input=json.dumps(payload),
                           capture_output=True, text=True, timeout=12)
        if r.returncode == 0:
            result = json.loads(r.stdout)
            if isinstance(result, dict) and type(result.get("ok")) is bool:
                return result
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"ok": False, "error": "Control unavailable; check status before retrying"}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def address_string(self):
        return "nginx"

    def log_message(self, *_):
        pass

    def response(self, status, data):
        raw = json.dumps(data, ensure_ascii=True).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def user(self):
        values = self.headers.get_all("X-Arena-Operator") or []
        if len(values) == 1 and values[0] in ROLES:
            return values[0]
        return None

    def do_GET(self):
        user = self.user()
        if not user:
            return self.response(403, {"ok":False})
        if self.path != "/api/operator":
            return self.response(404, {"ok":False})
        result = broker({"op":"list","role":user})
        return self.response(200 if result["ok"] else 503, result)

    def do_POST(self):
        user = self.user()
        if (not user or self.headers.get_all("Origin") not in [[o] for o in ORIGINS]
                or self.headers.get_all("X-Arena-Action") != ["1"]
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            return self.response(403, {"ok":False})
        if self.path != "/api/operator":
            return self.response(404, {"ok":False})
        try:
            lengths = self.headers.get_all("Content-Length") or []
            if (len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                    or not 0 < int(lengths[0]) <= 8192
                    or self.headers.get_all("Content-Type") != ["application/json"]
                    or self.headers.get("Transfer-Encoding") is not None):
                raise ValueError
            req = json.loads(self.rfile.read(int(lengths[0])))
            if not isinstance(req,dict):
                raise ValueError
            if req.get("op")=="save":
                if (set(req)!={"op","slot","url"} or type(req["slot"]) is not int
                        or not 1<=req["slot"]<=8 or not isinstance(req["url"],str)
                        or not 1<=len(req["url"])<=2048):
                    raise ValueError
            elif (set(req)!={"op","slots"} or req["op"] not in ("start","stop")
                    or not isinstance(req["slots"],list) or not 1<=len(req["slots"])<=8
                    or any(type(i) is not int or not 1<=i<=8 for i in req["slots"])
                    or len(set(req["slots"]))!=len(req["slots"])):
                raise ValueError
        except (OSError, ValueError, TypeError, RecursionError):
            return self.response(400, {"ok":False,"error":"Invalid selection"})
        slots=req["slots"] if req["op"]!="save" else [req["slot"]]
        if not set(slots).issubset(ROLES[user]):
            return self.response(403, {"ok":False,"error":"Camera not permitted"})
        # Role comes only from nginx's authenticated identity, never from JSON.
        result = broker({**req,"role":user})
        print(f"Operator {user}: {req['op']} slots={slots} accepted={result['ok']}", flush=True)
        return self.response(202 if result["ok"] else 409,result)


class UnixHTTP(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 16


def main():
    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    with UnixHTTP(SOCKET, Handler) as httpd:
        os.chmod(SOCKET, 0o660)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
