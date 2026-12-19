#!/bin/bash
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
REPO=$(cd "$SRC/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
WEB=/usr/local/lib/arena76-operator
LIB=/usr/local/lib/arena76-destination
STATIC=/usr/local/share/arena76-operator
SITE=/etc/nginx/sites-available/arena76-operator
AS=arena76-portal-auth.service
UNIT=/etc/systemd/system/arena76-portal-auth.service
OS=arena76-operator.service
BASE=ef4c56e1a56319b96685283a671f6dd61e1ebcdd
systemctl is-active --quiet "$AS"
systemctl is-active --quiet "$OS"
test -f /var/lib/arena76-portal-auth/users.json
for pair in "portal_auth.py:$AUTH/portal_auth.py" "operator_web.py:$WEB/operator_web.py" "operator_broker.py:$LIB/operator_broker.py" "static/portal-session.js:$STATIC/portal-session.js" "deploy/arena76-portal-443.nginx:$SITE"; do
    path=${pair%%:*}
    installed=${pair#*:}
    if ! git -C "$REPO" show "$BASE:local-web/$path" | cmp -s - "$installed"; then
        echo "Unexpected installed version: $installed. No changes made."
        exit 1
    fi
done
for p in "$AUTH/audit_events.py" "$WEB/audit_events.py" "$LIB/audit_events.py" "$STATIC/audit.html" "$STATIC/audit.js" "$STATIC/audit.css"; do
    if test -e "$p" || test -L "$p"; then echo "Existing path: $p"; exit 1; fi
done
# Gunicorn 25.1.0 may hang before spawning a worker when its optional
# control socket cannot be created in the read-only service filesystem.
# Keep the systemd sandbox; disable only the unused Gunicorn control socket.
if ! /usr/bin/gunicorn --help | grep -- '--no-control-socket' >/dev/null; then
    echo "Installed Gunicorn does not expose --no-control-socket; review before migration."
    exit 1
fi
if ! git -C "$REPO" show "$BASE:local-web/deploy/arena76-portal-auth.service" | cmp -s - "$UNIT" &&
   ! cmp -s "$SRC/deploy/arena76-portal-auth.service" "$UNIT"; then
    echo "Unexpected installed auth unit. No changes made."
    exit 1
fi
nginx -t
BACKUP=$(mktemp -d /root/arena76-audit-XXXXXXXX)
cp -a "$AUTH/portal_auth.py" "$WEB/operator_web.py" "$LIB/operator_broker.py" "$STATIC/portal-session.js" "$BACKUP/"
cp -a "$SITE" "$BACKUP/site"
cp -a "$UNIT" "$BACKUP/arena76-portal-auth.service"
echo "Backup: $BACKUP"
replace(){
    local src=$1 dest=$2 mode=$3 tmp
    tmp=$(mktemp "$(dirname "$dest")/.arena-update-XXXXXXXX")
    install -o root -g root -m "$mode" "$src" "$tmp"
    mv -fT "$tmp" "$dest"
}
wait_ready(){
    # The listening socket alone does not establish worker readiness.
    local a b
    for i in $(seq 1 20); do
        a=$(runuser -u www-data -- curl --unix-socket /run/arena76-portal-auth/auth.sock \
            --max-time 2 -s -o /dev/null -w '%{http_code}' http://localhost/api/session) || a=000
        b=$(runuser -u www-data -- curl --unix-socket /run/arena76-operator/api.sock \
            --max-time 2 -s -o /dev/null -w '%{http_code}' http://localhost/api/operator) || b=000
        if test "$a" = 401 && { test "$b" = 401 || test "$b" = 403; }; then
            echo "Auth and operator sockets respond: $a / $b"
            return 0
        fi
        echo "Waiting for API workers: auth=$a operator=$b"
        sleep 1
    done
    echo "API worker readiness failed"
    journalctl -u "$AS" -n 20 --no-pager
    return 1
}
rollback(){
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "Failed at line $line (exit $rc). Restoring previous portal."
    replace "$BACKUP/portal_auth.py" "$AUTH/portal_auth.py" 0644
    replace "$BACKUP/operator_web.py" "$WEB/operator_web.py" 0644
    replace "$BACKUP/operator_broker.py" "$LIB/operator_broker.py" 0755
    replace "$BACKUP/portal-session.js" "$STATIC/portal-session.js" 0644
    replace "$BACKUP/site" "$SITE" 0644
    rm -f "$AUTH/audit_events.py" "$WEB/audit_events.py" "$LIB/audit_events.py" "$STATIC/audit.html" "$STATIC/audit.js" "$STATIC/audit.css"
    # Keep the independent Gunicorn correction, even on Audit rollback.
    systemctl daemon-reload
    systemctl restart "$AS" "$OS"
    wait_ready || echo "Previous portal readiness not confirmed; inspect auth journal."
    nginx -t && systemctl reload nginx
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
replace "$SRC/deploy/arena76-portal-auth.service" "$UNIT" 0644
systemctl daemon-reload
for dir in "$AUTH" "$WEB" "$LIB"; do
    replace "$SRC/audit_events.py" "$dir/audit_events.py" 0644
done
replace "$SRC/portal_auth.py" "$AUTH/portal_auth.py" 0644
replace "$SRC/operator_web.py" "$WEB/operator_web.py" 0644
replace "$SRC/operator_broker.py" "$LIB/operator_broker.py" 0755
for p in portal-session.js audit.html audit.css audit.js; do
    replace "$SRC/static/$p" "$STATIC/$p" 0644
done
replace "$SRC/deploy/arena76-portal-443.nginx" "$SITE" 0644
nginx -t
systemctl restart "$AS" "$OS"
wait_ready
systemctl reload nginx
python3 - "$SRC" <<'PY'
import json,secrets,ssl,sys,time
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,HTTPSHandler,HTTPCookieProcessor,Request
from urllib.error import HTTPError,URLError
from urllib.parse import urlencode
from http.cookiejar import CookieJar
from html.parser import HTMLParser
sys.path.insert(0,sys.argv[1])
from portal_auth import create_app,account_revision
cfg=Path("/etc/arena76/portal-auth")
db=Path("/var/lib/arena76-portal-auth/users.json")
secret=(cfg/"session-secret").read_text().strip()
app=create_app(db,secret)
signer=app.session_interface.get_signing_serializer(app)
users=json.loads(db.read_text())["users"]
base="https://192.168.1.205"
ctx=ssl.create_default_context(cafile="/etc/arena76/operator-tls/ca.crt")
opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx))
def cookie(scope):
    s={"username":scope,"csrf_token":secrets.token_urlsafe(32),"_permanent":True}
    if scope=="viewer": s["observer"]=True
    else: s["revision"]=account_revision(secret,scope,users[scope])
    return signer.dumps(s)
def call(path,scope=None):
    headers={"Cookie":"arena76_session="+cookie(scope)} if scope else {}
    req=Request(base+path,headers=headers)
    for attempt in range(5):
        try:
            with opener.open(req,timeout=15) as r:
                return r.status,r.read(1024*1024)
        except HTTPError as e:
            code=e.code
            e.close()
            if code in (429,502,503,504) and attempt<4:
                time.sleep(1)
                continue
            return code,b""
        except (TimeoutError,URLError,ConnectionError) as exc:
            print(path,"transport error",type(exc).__name__,f"attempt {attempt+1}/5",flush=True)
            if attempt==4:
                raise
            time.sleep(1)
for _ in range(12):
    code,_=call("/audit","admin")
    if code==200: break
    time.sleep(1)
assert code==200,("audit page",code)
assert call("/api/audit")[0]==401
for scope in ("volleyball","curling","viewer"):
    for path in ("/audit","/api/audit"):
        assert call(path,scope)[0]==403,(scope,path)
    print(scope,"Audit denied",flush=True)
# Exercise a real observer login without changing account or media settings.
guest=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx),HTTPCookieProcessor(CookieJar()))
class Token(HTMLParser):
    value=None
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag=="input" and d.get("name")=="csrf_token": self.value=d.get("value")
with guest.open(base+"/login",timeout=15) as r:
    parser=Token();parser.feed(r.read().decode())
assert parser.value
since=int(time.time())-1
with guest.open(Request(base+"/login",data=urlencode({"mode":"viewer","csrf_token":parser.value}).encode()),timeout=15) as r:
    assert r.status==200 and r.url.endswith("/monitoring")
for _ in range(10):
    code,body=call("/api/audit","admin")
    if code==200:
        data=json.loads(body)
        if any(e["action"]=="login" and e["scope"]=="viewer" and e["time"]>=since for e in data["events"]):
            break
    time.sleep(1)
else:
    raise AssertionError("New observer event not visible in Audit")
assert data["ok"] and len(data["events"])<=500
assert all(set(e)<={"time","action","scope","actor","status","slots","target","command","bitrate","audio_mode","target_scope","login_changed","password_changed"} for e in data["events"])
print("admin Audit HTTP 200; observer login recorded",flush=True)
PY
trap - ERR
echo "Audit installed. Gunicorn control socket disabled. No media services restarted."
