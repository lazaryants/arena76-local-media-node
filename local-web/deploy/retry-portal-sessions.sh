#!/bin/bash
# Resume after enable-portal-sessions.sh created credentials and rolled back.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
CONFIG=/etc/arena76/portal-auth
UNIT=/etc/systemd/system/arena76-portal-auth.service
SITE=/etc/nginx/sites-available/arena76-operator
STATIC=/usr/local/share/arena76-operator
SERVICE=arena76-portal-auth.service
BASE=https://192.168.1.205:8443
CA=/etc/arena76/operator-tls/ca.crt
test -d "$AUTH" && test -f "$UNIT" && test -f "$CA"
test "$(stat -c '%u:%a' "$CONFIG")" = 0:700
for p in users.json session-secret; do
    test "$(stat -c '%u:%a' "$CONFIG/$p")" = 0:600
done
# Do not replace credentials or edit nginx when the migration already succeeded.
grep -q 'auth_basic "Arena76 operator"' "$SITE"
if systemctl is-active --quiet "$SERVICE"; then
    echo "Auth service already running; inspect state before retry"
    exit 1
fi
/usr/bin/python3 -c 'import flask, werkzeug'
for p in portal_auth.py portal_access_control.py templates/login.html; do
    cmp -s "$SRC/$p" "$AUTH/$p" || { echo "Unexpected installed auth file: $p"; exit 1; }
done
cmp -s "$SRC/deploy/arena76-portal-auth.service" "$UNIT"
nginx -t
BACKUP=$(mktemp -d /root/arena76-portal-retry-XXXXXXXX)
cp -a "$SITE" "$BACKUP/site"
cp -a "$STATIC" "$BACKUP/static"
echo "Backup: $BACKUP"
SINCE=$(date '+%Y-%m-%d %H:%M:%S')
rollback() {
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "FAILED at line $line (exit $rc)"
    echo "===== AUTH SERVICE LOG ====="
    journalctl -u "$SERVICE" --since "$SINCE" --no-pager -n 50
    echo "===== NGINX AUTH ERRORS ====="
    if test -r /var/log/nginx/error.log; then
        tail -n 120 /var/log/nginx/error.log | grep -E 'arena76-portal-auth|/_arena_auth|auth request unexpected status' | tail -n 20
    fi
    cp -a "$BACKUP/site" "$SITE"
    cp -a "$BACKUP/static/." "$STATIC/"
    rm -f "$STATIC/portal-session.js" "$STATIC/portal-login.css"
    if nginx -t && systemctl reload nginx; then
        systemctl disable --now "$SERVICE"
        echo "Previous portal restored; credentials retained."
    else
        echo "Rollback nginx reload not confirmed. Inspect nginx before proceeding."
    fi
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
echo "===== START AUTH SERVICE ONLY ====="
systemctl start "$SERVICE"
for i in $(seq 1 15); do
    if test -S /run/arena76-portal-auth/auth.sock; then break; fi
    sleep 1
done
for user in root www-data; do
    status=$(runuser -u "$user" -- curl --unix-socket /run/arena76-portal-auth/auth.sock --noproxy '*' -sS -o /dev/null -w '%{http_code}' --max-time 5 http://localhost/api/session)
    echo "$user -> auth socket: HTTP $status (expected 401)"
    test "$status" = 401
done
echo "===== SWITCH NGINX ====="
for p in operator.html operator-monitoring.html operator.js portal-session.js portal-login.css; do
    install -o root -g root -m 0644 "$SRC/static/$p" "$STATIC/$p"
done
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-session.nginx" "$SITE"
nginx -t
systemctl reload nginx
# Reload returns before workers necessarily start accepting requests.
# Wait for the new login route (old Basic auth would return 401).
echo "===== WAIT FOR NEW LOGIN PAGE ====="
status=000
for i in $(seq 1 12); do
    status=$(curl --noproxy '*' --cacert "$CA" -sS -o /dev/null -w '%{http_code}' --max-time 5 "$BASE/login") || status=000
    echo "GET /login: HTTP $status (expected 200)"
    if test "$status" = 200; then break; fi
    sleep 1
done
test "$status" = 200
echo "===== UNAUTHENTICATED HTTPS ====="
for path in / /api/session /api/operator /api/remote /preview/1.jpg; do
    expected=401
    if test "$path" = /; then expected=302; fi
    status=$(curl --noproxy '*' --cacert "$CA" -sS -o /dev/null -w '%{http_code}' --max-time 5 "$BASE$path")
    echo "GET $path: HTTP $status (expected $expected)"
    test "$status" = "$expected"
done
echo "===== AUTHENTICATED HTTPS / ROLE CHECKS ====="
python3 - "$SRC" "$CONFIG" <<'PY'
import json, secrets, ssl, sys
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, HTTPSHandler, Request
from urllib.error import HTTPError
sys.path.insert(0,sys.argv[1])
from portal_auth import create_app
cfg=Path(sys.argv[2])
app=create_app(cfg/"users.json",(cfg/"session-secret").read_text().strip())
serializer=app.session_interface.get_signing_serializer(app)
base="https://192.168.1.205:8443"
ctx=ssl.create_default_context(cafile="/etc/arena76/operator-tls/ca.crt")
opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx))
def call(path, cookie, data=None, csrf=None):
    headers={"Cookie":"arena76_session="+cookie}
    if data is not None:
        headers.update({"Content-Type":"application/json","Origin":base,"X-Arena-Action":"1"})
        if csrf:
            headers["X-CSRF-Token"]=csrf
    req=Request(base+path,data=data,headers=headers)
    try:
        with opener.open(req,timeout=15) as r:
            return r.status,r.read()
    except HTTPError as e:
        return e.code,e.read()
for user,slots in (("volleyball",list(range(1,7))),("curling",[7,8]),("admin",list(range(1,9)))):
    csrf=secrets.token_urlsafe(32)
    cookie=serializer.dumps({"username":user,"csrf_token":csrf,"_permanent":True})
    code,data=call("/api/operator",cookie)
    print(user,"GET /api/operator:",code,flush=True)
    assert code==200 and [r["camera"] for r in json.loads(data)["items"]]==slots,(user,code)
    # Empty JSON is invalid, so neither of the following can execute an action.
    for token,expected in ((None,403),(csrf,400)):
        status,_=call("/api/operator",cookie,b"{}",token)
        print(user,"invalid POST, CSRF",bool(token),":",status,flush=True)
        assert status==expected,(user,"CSRF",status,expected)
    if user!="admin":
        assert call("/api/remote",cookie)[0]==403
        assert call("/preview/"+("7" if user=="volleyball" else "1")+".jpg",cookie)[0]==403
    else:
        assert call("/api/remote",cookie)[0]==200
    print(user,"HTTPS scope and CSRF OK")
PY
systemctl enable "$SERVICE"
trap - ERR
echo "Flask session portal installed. Existing passwords and streams unchanged."
