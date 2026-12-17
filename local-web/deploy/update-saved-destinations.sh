#!/bin/bash
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
WEB=/usr/local/lib/arena76-operator/operator_web.py
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
STATIC=/usr/local/share/arena76-operator
AS=arena76-portal-auth.service
OS=arena76-operator.service
systemctl is-active --quiet "$AS"
systemctl is-active --quiet "$OS"
test "$(stat -c '%u:%a' /etc/arena76/operator-streams)" = 0:700
BACKUP=$(mktemp -d /root/arena76-destinations-XXXXXXXX)
cp -a "$AUTH/portal_auth.py" "$WEB" "$BROKER" "$BACKUP/"
cp -a "$STATIC" "$BACKUP/static"
echo "Backup: $BACKUP"
rollback(){
    rc=$?
    trap - ERR
    set +e
    echo "Update failed; restoring portal code. Destination data retained."
    cp -a "$BACKUP/portal_auth.py" "$AUTH/portal_auth.py"
    cp -a "$BACKUP/operator_web.py" "$WEB"
    cp -a "$BACKUP/operator_broker.py" "$BROKER"
    cp -a "$BACKUP/static/." "$STATIC/"
    systemctl restart "$AS" "$OS"
    exit "$rc"
}
trap rollback ERR
install -o root -g root -m 0644 "$SRC/portal_auth.py" "$AUTH/portal_auth.py"
install -o root -g root -m 0644 "$SRC/operator_web.py" "$WEB"
install -o root -g root -m 0755 "$SRC/operator_broker.py" "$BROKER"
for p in operator.html operator-monitoring.html operator.js operator.css; do
    install -o root -g root -m 0644 "$SRC/static/$p" "$STATIC/$p"
done
systemctl restart "$AS" "$OS"
for i in $(seq 1 15); do
    if test -S /run/arena76-portal-auth/auth.sock && test -S /run/arena76-operator/api.sock; then break; fi
    sleep 1
done
for role in volleyball curling admin; do
    printf '{"op":"list","role":"%s"}' "$role" | runuser -u arena-operator -- sudo -n "$BROKER" |
    python3 -c 'import json,sys; d=json.load(sys.stdin); role=sys.argv[1]; assert d["ok"] and len(d["items"])=={"admin":8,"volleyball":6,"curling":2}[role]; assert all("profiles" in i and "selected_profile" in i for i in d["items"]); print(role,"Saved destinations OK")' "$role"
done
python3 - "$SRC" <<'PY'
import json,secrets,ssl,sys,time
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,HTTPSHandler,Request
sys.path.insert(0,sys.argv[1])
from portal_auth import create_app
cfg=Path("/etc/arena76/portal-auth")
app=create_app(cfg/"users.json",(cfg/"session-secret").read_text().strip())
signer=app.session_interface.get_signing_serializer(app)
opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile="/etc/arena76/operator-tls/ca.crt")))
base="https://192.168.1.205:8443"
for user,ids in (("volleyball",list(range(1,7))),("curling",[7,8]),("admin",list(range(1,9)))):
    c=signer.dumps({"username":user,"csrf_token":secrets.token_urlsafe(32),"_permanent":True})
    req=Request(base+"/api/operator",headers={"Cookie":"arena76_session="+c})
    for attempt in range(10):
        try:
            with opener.open(req,timeout=15) as r:
                data=json.load(r)
            break
        except OSError:
            if attempt==9: raise
            time.sleep(1)
    assert data["ok"] and [i["camera"] for i in data["items"]]==ids
    assert all("profiles" in i and "selected_profile" in i for i in data["items"])
    print(user,"HTTPS destination list OK",flush=True)
PY
trap - ERR
echo "Saved destinations installed. No media services restarted."
