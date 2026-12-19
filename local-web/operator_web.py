#!/usr/bin/env python3
"""JSON API reachable exclusively through nginx's authenticated Unix socket."""
import json
import os
import re
import socketserver
import subprocess
from http.server import BaseHTTPRequestHandler
from urllib.request import build_opener, ProxyHandler
from audit_events import control_event

SOCKET = "/run/arena76-operator/api.sock"
ORIGINS = {"https://studio.arena76.top", "https://192.168.1.205",
           "https://studio.arena76.top:8443", "https://192.168.1.205:8443",
           "https://lstudio.arena76.top", "https://vstudio.arena76.top"}
BROKER = "/usr/local/lib/arena76-destination/operator_broker.py"
ROLES = {"volleyball": frozenset(range(1,7)), "curling": frozenset((7,8)), "admin": frozenset(range(1,9)), "viewer": frozenset(range(1,9))}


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


def add_local_readiness(result):
    # Read-only loopback MediaMTX API; never return source URLs or unrelated fields.
    if not result.get("ok"):
        return result
    paths = None
    try:
        opener=build_opener(ProxyHandler({}))
        with opener.open("http://127.0.0.1:9997/v3/paths/list?itemsPerPage=100", timeout=2) as response:
            data=json.loads(response.read(1024*1024))
        paths={p["name"]:p.get("ready") is True for p in data["items"] if isinstance(p,dict) and "name" in p}
    except (OSError,ValueError,KeyError,TypeError):
        pass
    for item in result["items"]:
        i=item["camera"]
        path=(f"volleyball{i}" if i<=6 else f"curling{i-6}")+"-h264"
        item["local_ready"]=None if paths is None else paths.get(path,False)
    return result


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
        if self.path == "/api/audit":
            if user!="admin":
                return self.response(403,{"ok":False})
            result=broker({"op":"audit_list","role":user})
            return self.response(200 if result["ok"] else 503,result)
        if self.path == "/api/encoding":
            if user!="admin":
                return self.response(403, {"ok":False})
            result=broker({"op":"encoding_list","role":user})
            return self.response(200 if result["ok"] else 503,result)
        if self.path == "/api/remote":
            if user!="admin":
                return self.response(403, {"ok":False})
            result=broker({"op":"remote_list","role":user})
            return self.response(200 if result["ok"] else 503,result)
        if self.path != "/api/operator":
            return self.response(404, {"ok":False})
        result = add_local_readiness(broker({"op":"list","role":user}))
        return self.response(200 if result["ok"] else 503, result)

    def do_POST(self):
        user = self.user()
        if (not user or user=="viewer" or self.headers.get_all("Origin") not in [[o] for o in ORIGINS]
                or self.headers.get_all("X-Arena-Action") != ["1"]
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            return self.response(403, {"ok":False})
        if self.path not in ("/api/operator","/api/remote","/api/encoding"):
            return self.response(404, {"ok":False})
        if self.path in ("/api/remote","/api/encoding") and user!="admin":
            return self.response(403, {"ok":False})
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
            if self.path=="/api/encoding":
                if req.get("op")=="encoding_save":
                    if (set(req)!={"op","slots","bitrate"} or type(req["bitrate"]) is not int
                            or not 2500<=req["bitrate"]<=8000 or req["bitrate"]%500
                            or not isinstance(req["slots"],list) or not 1<=len(req["slots"])<=8
                            or any(type(i) is not int or not 1<=i<=8 for i in req["slots"])
                            or len(set(req["slots"]))!=len(req["slots"])):
                        raise ValueError
                elif req.get("op")=="encoding_apply":
                    if (set(req)!={"op","slot","confirm"} or type(req["slot"]) is not int
                            or not 1<=req["slot"]<=8 or req["confirm"] is not True):
                        raise ValueError
                else:
                    raise ValueError
            elif self.path=="/api/remote":
                if (set(req)!={"op","target","slots","action"} or req["op"]!="remote_action"
                        or req["target"] not in ("relay","jpeg")
                        or req["action"] not in ("start","stop","enable","disable")
                        or not isinstance(req["slots"],list) or not 1<=len(req["slots"])<=8
                        or any(type(i) is not int or not 1<=i<=8 for i in req["slots"])
                        or len(set(req["slots"]))!=len(req["slots"])
                        or (req["action"] in ("enable","disable") and len(req["slots"])!=1)):
                    raise ValueError
            elif req.get("op")=="diagnostics":
                if set(req)!={"op","slot"} or type(req["slot"]) is not int or not 1<=req["slot"]<=8:
                    raise ValueError
            elif isinstance(req.get("op"),str) and req["op"] in ("profile_add","profile_edit","profile_select","profile_delete","profile_read"):
                op=req["op"]
                fields={"op","slot"}
                if op in ("profile_edit","profile_select","profile_delete","profile_read"):
                    fields.add("id")
                if op in ("profile_add","profile_edit"):
                    fields.update(("name","url"))
                if "audio_mode" in req and op in ("profile_add","profile_edit"):
                    fields.add("audio_mode")
                    if not isinstance(req["audio_mode"],str) or req["audio_mode"] not in ("auto","source","silent","none"):
                        raise ValueError
                if set(req)!=fields or type(req["slot"]) is not int or not 1<=req["slot"]<=8:
                    raise ValueError
                if "id" in fields and (not isinstance(req["id"],str) or not re.fullmatch(r"current|[0-9a-f]{32}",req["id"])):
                    raise ValueError
                if "name" in fields and (not isinstance(req["name"],str) or not 1<=len(req["name"].strip())<=64
                        or not isinstance(req["url"],str) or not (0 if op=="profile_edit" else 1)<=len(req["url"])<=2048):
                    raise ValueError
            elif req.get("op")=="save":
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
        slots=[req["slot"]] if "slot" in req else req["slots"]
        if not set(slots).issubset(ROLES[user]):
            return self.response(403, {"ok":False,"error":"Camera not permitted"})
        # Role comes only from nginx's authenticated identity, never from JSON.
        result = broker({**req,"role":user})
        actors=self.headers.get_all("X-Arena-Actor") or []
        actor=actors[0] if len(actors)==1 and re.fullmatch(r"[A-Za-z0-9_-]{1,64}",actors[0]) else user
        control_event(req,user,actor,result)
        print(f"Operator {user}: {req['op']} {req.get('target','')} {req.get('action','')} slots={slots} accepted={result['ok']}", flush=True)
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

