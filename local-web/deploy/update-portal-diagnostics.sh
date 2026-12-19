#!/bin/bash
# Install authentication correction and scoped relay diagnostics only.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
WEB=/usr/local/lib/arena76-operator/operator_web.py
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
WORKER=/usr/local/lib/arena76-destination/destination_worker.py
STATIC=/usr/local/share/arena76-operator
AS=arena76-portal-auth.service
OS=arena76-operator.service
test -f /var/lib/arena76-portal-auth/users.json
systemctl is-active --quiet "$AS"
systemctl is-active --quiet "$OS"
BACKUP=$(mktemp -d /root/arena76-diagnostics-XXXXXXXX)
cp -a "$AUTH/portal_auth.py" "$WEB" "$BROKER" "$WORKER" "$STATIC/operator.js" "$STATIC/operator.css" "$BACKUP/"
echo "Backup: $BACKUP"
rollback(){
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "Failure at line $line (exit $rc). Restoring portal code."
    cp -a "$BACKUP/portal_auth.py" "$AUTH/portal_auth.py"
    cp -a "$BACKUP/operator_web.py" "$WEB"
    cp -a "$BACKUP/operator_broker.py" "$BROKER"
    cp -a "$BACKUP/destination_worker.py" "$WORKER"
    cp -a "$BACKUP/operator.js" "$STATIC/operator.js"
    cp -a "$BACKUP/operator.css" "$STATIC/operator.css"
    systemctl restart "$AS" "$OS"
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
install -o root -g root -m 0644 "$SRC/portal_auth.py" "$AUTH/portal_auth.py"
install -o root -g root -m 0644 "$SRC/operator_web.py" "$WEB"
install -o root -g root -m 0755 "$SRC/operator_broker.py" "$BROKER"
# Running relay processes keep their already loaded code until next start.
install -o root -g root -m 0644 "$SRC/destination_worker.py" "$WORKER"
for p in operator.js operator.css; do
    install -o root -g root -m 0644 "$SRC/static/$p" "$STATIC/$p"
done
systemctl restart "$AS" "$OS"
for i in $(seq 1 15); do
    if test -S /run/arena76-portal-auth/auth.sock && test -S /run/arena76-operator/api.sock; then break; fi
    sleep 1
done
python3 - "$SRC" <<'PY'
import json,secrets,ssl,sys,time
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,HTTPSHandler,Request
from urllib.error import HTTPError
sys.path.insert(0,sys.argv[1])
from portal_auth import create_app,account_revision
cfg=Path("/etc/arena76/portal-auth")
db=Path("/var/lib/arena76-portal-auth/users.json")
secret=(cfg/"session-secret").read_text().strip()
app=create_app(db,secret)
signer=app.session_interface.get_signing_serializer(app)
users=json.loads(db.read_text())["users"]
base="https://192.168.1.205"
opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile="/etc/arena76/operator-tls/ca.crt")))
def call(scope,slot):
    token=secrets.token_urlsafe(32)
    session={"username":scope,"csrf_token":token,"_permanent":True}
    if scope=="viewer":
        session["observer"]=True
    else:
        session["revision"]=account_revision(secret,scope,users[scope])
    cookie=signer.dumps(session)
    req=Request(base+"/api/operator",headers={"Cookie":"arena76_session="+cookie,
        "Origin":base,"X-CSRF-Token":token,"X-Arena-Action":"1","Content-Type":"application/json"},
        data=json.dumps({"op":"diagnostics","slot":slot}).encode())
    for attempt in range(5):
        try:
            with opener.open(req,timeout=15) as r:
                return r.status,json.load(r)
        except HTTPError as e:
            code=e.code
            e.close()
            if code in (409,429,502,503,504) and attempt<4:
                time.sleep(1)
                continue
            return code,{}
for scope,slot,expected in (("admin",1,202),("volleyball",1,202),("curling",7,202),("volleyball",7,403),("curling",1,403),("viewer",1,403)):
    code,data=call(scope,slot)
    assert code==expected,(scope,slot,code)
    if code==202:
        assert data["ok"] and isinstance(data["events"],list)
        assert all(set(e)<= {"time","code","bytes"} for e in data["events"])
    print(scope,"camera",slot,"diagnostics HTTP",code,"OK",flush=True)
PY
trap - ERR
echo "Diagnostics installed; media services unchanged."
