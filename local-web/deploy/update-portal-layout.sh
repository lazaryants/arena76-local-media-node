#!/bin/bash
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
STATIC=/usr/local/share/arena76-operator
SITE=/etc/nginx/sites-available/arena76-operator
SERVICE=arena76-portal-auth.service
systemctl is-active --quiet "$SERVICE"
grep -q 'auth_request /_arena_auth;' "$SITE"
nginx -t
BACKUP=$(mktemp -d /root/arena76-layout-XXXXXXXX)
cp -a "$SITE" "$BACKUP/site"
cp -a "$AUTH/portal_auth.py" "$BACKUP/portal_auth.py"
cp -a "$STATIC" "$BACKUP/static"
echo "Backup: $BACKUP"
rollback(){
    rc=$?
    trap - ERR
    set +e
    echo "Update failed; restoring previous portal files."
    cp -a "$BACKUP/site" "$SITE"
    cp -a "$BACKUP/portal_auth.py" "$AUTH/portal_auth.py"
    cp -a "$BACKUP/static/." "$STATIC/"
    systemctl restart "$SERVICE"
    nginx -t && systemctl reload nginx
    exit "$rc"
}
trap rollback ERR
install -o root -g root -m 0644 "$SRC/portal_auth.py" "$AUTH/portal_auth.py"
for p in operator.html operator-monitoring.html operator.js operator.css portal-session.js portal-login.css; do
    install -o root -g root -m 0644 "$SRC/static/$p" "$STATIC/$p"
done
# local.js and theme.js are served directly from the existing checkout.
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-session.nginx" "$SITE"
nginx -t
systemctl restart "$SERVICE"
for i in $(seq 1 15); do
    if test -S /run/arena76-portal-auth/auth.sock; then break; fi
    sleep 1
done
systemctl reload nginx
python3 - "$SRC" <<'PY'
import json,secrets,ssl,sys,time
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,HTTPSHandler,Request
from urllib.error import HTTPError
sys.path.insert(0,sys.argv[1])
from portal_auth import create_app
cfg=Path("/etc/arena76/portal-auth")
app=create_app(cfg/"users.json",(cfg/"session-secret").read_text().strip())
signer=app.session_interface.get_signing_serializer(app)
opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile="/etc/arena76/operator-tls/ca.crt")))
base="https://192.168.1.205:8443"
def call(path,cookie=None):
    req=Request(base+path,headers={"Cookie":"arena76_session="+cookie} if cookie else {})
    try:
        with opener.open(req,timeout=15) as r:
            return r.status,r.read(1024*1024)
    except HTTPError as e:
        return e.code,b""
def cookie(user):
    return signer.dumps({"username":user,"csrf_token":secrets.token_urlsafe(32),"_permanent":True})
v=cookie("volleyball")
for _ in range(12):
    code,_=call("/monitoring",v)
    if code==200:
        break
    time.sleep(1)
assert code==200,("monitoring",code)
assert call("/api/status")[0]==401
for user,ids in (("volleyball",list(range(1,7))),("curling",[7,8]),("admin",list(range(1,9)))):
    c=cookie(user)
    assert call("/monitoring",c)[0]==200
    code,body=call("/api/status",c)
    assert code==200,(user,code)
    data=json.loads(body)
    assert [r["id"] for r in data["cameras"]]==ids,(user,"camera scope")
    if user!="admin":
        assert "host" not in data
        assert call("/api/remote",c)[0]==403
        assert call("/preview/"+("7" if user=="volleyball" else "1")+".jpg",c)[0]==403
        assert call(("/curling1-h264/" if user=="volleyball" else "/volleyball1-h264/"),c)[0]==403
    print(user,"Monitoring scope OK",flush=True)
PY
trap - ERR
echo "Portal layout updated. No media services restarted."
