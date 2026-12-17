#!/bin/bash
set -euo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
CONFIG=/etc/arena76/portal-auth
UNIT=/etc/systemd/system/arena76-portal-auth.service
SITE=/etc/nginx/sites-available/arena76-operator
STATIC=/usr/local/share/arena76-operator
OLD=/etc/nginx/arena76-operator.htpasswd
test -f "$OLD" && test -f "$SITE"
for p in "$AUTH" "$CONFIG" "$UNIT"; do test ! -e "$p"; done
/usr/bin/python3 -c 'import flask, werkzeug'
test -x /usr/bin/gunicorn
nginx -V 2>&1 | grep -q -- --with-http_auth_request_module
nginx -t
TMP=$(mktemp -d /run/arena76-auth-XXXXXXXX)
trap 'rm -rf "$TMP"' EXIT
# Read the existing passwords, verify old SHA512-crypt hashes, and migrate
# to the original project's Werkzeug UserStore. No password in argv/logs.
python3 - "$SRC" "$OLD" "$TMP" <<'PY'
import getpass, hmac, secrets, subprocess, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from portal_access_control import UserStore
old=dict(line.split(":",1) for line in Path(sys.argv[2]).read_text().splitlines())
assert set(old)=={"admin","volleyball","curling"}
root=Path(sys.argv[3])
store=UserStore(root/"users.json")
for user in ("volleyball","curling","admin"):
    while True:
        p=getpass.getpass("Existing "+user+" password: ")
        h=old[user]
        if "\n" in p or "\r" in p or "\0" in p or not 6<=len(p)<=256:
            print("Invalid password length; try again.")
            continue
        candidate=subprocess.run(["/usr/bin/openssl","passwd","-6","-salt",h.split("$")[2],"-stdin"],input=p+"\n",text=True,capture_output=True,check=True).stdout.strip()
        if hmac.compare_digest(candidate,h):
            break
        print("Password does not match; try again.")
    store.set_user(user,p,"admin" if user=="admin" else "manager")
(root/"session-secret").write_text(secrets.token_hex(32)+"\n")
PY
BACKUP=$(mktemp -d /root/arena76-portal-sessions-XXXXXXXX)
cp -a "$SITE" "$BACKUP/site"
cp -a "$STATIC" "$BACKUP/static"
echo "Backup: $BACKUP"
rollback() {
    rc=$?
    trap - ERR
    cp -a "$BACKUP/site" "$SITE"
    cp -a "$BACKUP/static/." "$STATIC/"
    rm -f "$STATIC/portal-session.js" "$STATIC/portal-login.css"
    systemctl disable --now arena76-portal-auth.service || true
    nginx -t && systemctl reload nginx
    echo "Previous portal restored. Auth files retained for diagnosis."
    exit "$rc"
}
trap rollback ERR
if ! id arena-portal-auth >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --gid www-data arena-portal-auth
fi
install -d -o root -g root -m 0755 "$AUTH" "$AUTH/templates"
install -d -o root -g root -m 0700 "$CONFIG"
for p in users.json session-secret; do
    install -o root -g root -m 0600 "$TMP/$p" "$CONFIG/$p"
done
for p in portal_auth.py portal_access_control.py; do
    install -o root -g root -m 0644 "$SRC/$p" "$AUTH/$p"
done
install -o root -g root -m 0644 "$SRC/templates/login.html" "$AUTH/templates/login.html"
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-auth.service" "$UNIT"
systemctl daemon-reload
systemctl enable --now arena76-portal-auth.service
for i in $(seq 1 10); do
    if test -S /run/arena76-portal-auth/auth.sock; then break; fi
    sleep 1
done
# Verify authentication service before switching nginx.
test "$(curl --unix-socket /run/arena76-portal-auth/auth.sock --noproxy '*' -s -o /dev/null -w '%{http_code}' --max-time 5 http://localhost/api/session)" = 401
for p in operator.html operator-monitoring.html operator.js portal-session.js portal-login.css; do
    install -o root -g root -m 0644 "$SRC/static/$p" "$STATIC/$p"
done
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-session.nginx" "$SITE"
nginx -t
systemctl reload nginx
# Verify real TLS endpoint without credentials; operator APIs must be protected.
BASE=https://192.168.1.205:8443
for path in /api/session /api/operator /api/remote; do
    test "$(curl --noproxy '*' --cacert /etc/arena76/operator-tls/ca.crt -s -o /dev/null -w '%{http_code}' --max-time 5 "$BASE$path")" = 401
done
test "$(curl --noproxy '*' --cacert /etc/arena76/operator-tls/ca.crt -s -o /dev/null -w '%{http_code}' --max-time 5 "$BASE/")" = 302
# Exercise real nginx authorization with short-lived test cookies signed
# locally by root. No real passwords or credentials printed, no media action.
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
    assert code==200 and [r["camera"] for r in json.loads(data)["items"]]==slots,(user,code)
    # Empty JSON is invalid, so neither of the following can execute an action.
    assert call("/api/operator",cookie,b"{}")[0]==403,(user,"missing CSRF")
    assert call("/api/operator",cookie,b"{}",csrf)[0]==400,(user,"valid CSRF")
    if user!="admin":
        assert call("/api/remote",cookie)[0]==403
        assert call("/preview/"+("7" if user=="volleyball" else "1")+".jpg",cookie)[0]==403
    else:
        assert call("/api/remote",cookie)[0]==200
    print(user,"HTTPS scope and CSRF OK")
PY
trap - ERR
echo "Flask session portal installed. Existing passwords and streams unchanged."
