#!/bin/bash
# Install Configuration and startup bitrate support; do not restart encoders.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
REPO=$(cd "$SRC/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
WEB=/usr/local/lib/arena76-operator/operator_web.py
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
STATIC=/usr/local/share/arena76-operator
UNIT=/etc/systemd/system/arena76-operator.service
SITE=/etc/nginx/sites-available/arena76-operator
ENC=/etc/arena76/encoding
AS=arena76-portal-auth.service
OS=arena76-operator.service
BASE=59b33fa872a2af11b636ba37d67f35c4d4770574
test -f /var/lib/arena76-portal-auth/users.json
systemctl is-active --quiet "$AS"
systemctl is-active --quiet "$OS"
grep -q 'listen 192.168.1.205:443 ssl;' "$SITE"
nginx -t
# Do not replace a locally customized encoder script or unknown service.
for sport in volleyball curling; do
    name=arena-$sport-local-worker
    if ! git -C "$REPO" show "$BASE:deploy/v0.4/usr/local/sbin/$name" | cmp -s - "/usr/local/sbin/$name"; then
        echo "Installed $name differs from reviewed version. No changes made."
        exit 1
    fi
    count=6
    if test "$sport" = curling; then count=2; fi
    for i in $(seq 1 "$count"); do
        if ! systemctl show "arena-$sport@$i.service" -p ExecStart --value | grep -Fq "/usr/local/sbin/$name"; then
            echo "Unexpected encoder service arena-$sport@$i.service. No changes made."
            exit 1
        fi
    done
done
if test -e "$ENC" || test -L "$ENC"; then
    test ! -L "$ENC"
    test "$(stat -c '%u:%a' "$ENC")" = 0:755
    test ! -L "$ENC/bitrates.json"
    test "$(stat -c '%u:%a' "$ENC/bitrates.json")" = 0:644
    python3 - "$ENC/bitrates.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
assert isinstance(d,dict) and set(d)==set(map(str,range(1,9)))
assert all(type(v) is int and 2500<=v<=8000 and v%500==0 for v in d.values())
PY
fi
BACKUP=$(mktemp -d /root/arena76-encoding-XXXXXXXX)
cp -a "$AUTH/portal_auth.py" "$WEB" "$BROKER" "$UNIT" "$BACKUP/"
cp -a "$SITE" "$BACKUP/site"
cp -a "$STATIC" "$BACKUP/static"
for sport in volleyball curling; do
    cp -a "/usr/local/sbin/arena-$sport-local-worker" "$BACKUP/"
done
if test -d "$ENC"; then cp -a "$ENC" "$BACKUP/encoding"; fi
echo "Backup: $BACKUP"
rollback(){
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "Failed at line $line (exit $rc). Restoring previous code."
    cp -a "$BACKUP/portal_auth.py" "$AUTH/portal_auth.py"
    cp -a "$BACKUP/operator_web.py" "$WEB"
    cp -a "$BACKUP/operator_broker.py" "$BROKER"
    cp -a "$BACKUP/arena76-operator.service" "$UNIT"
    cp -a "$BACKUP/site" "$SITE"
    cp -a "$BACKUP/static/." "$STATIC/"
    rm -f "$STATIC/configuration.html" "$STATIC/configuration.js" "$STATIC/configuration.css"
    for sport in volleyball curling; do
        cp -a "$BACKUP/arena-$sport-local-worker" "/usr/local/sbin/arena-$sport-local-worker"
    done
    # Retain saved values if any, but old workers ignore them.
    systemctl daemon-reload
    systemctl restart "$AS" "$OS"
    nginx -t && systemctl reload nginx
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
if test ! -e "$ENC"; then
    install -d -o root -g root -m 0755 "$ENC"
    printf '%s\n' '{"1":4500,"2":4500,"3":4500,"4":4500,"5":4500,"6":4500,"7":4500,"8":4500}' > "$ENC/bitrates.json"
    chown root:root "$ENC/bitrates.json"
    chmod 0644 "$ENC/bitrates.json"
fi
for sport in volleyball curling; do
    name=arena-$sport-local-worker
    # Check pipeline construction only; no RTSP connection or NVENC session.
    timeout 20s runuser -u arena-stream -- env HOME=/var/lib/arena-stream \
        XDG_CACHE_HOME=/var/cache/arena-stream XDG_CONFIG_HOME=/var/lib/arena-stream/config \
        python3 -B "$REPO/deploy/v0.4/usr/local/sbin/$name" 1 --check
    install -o root -g root -m 0755 "$REPO/deploy/v0.4/usr/local/sbin/$name" "/usr/local/sbin/$name"
done
install -o root -g root -m 0644 "$SRC/portal_auth.py" "$AUTH/portal_auth.py"
install -o root -g root -m 0644 "$SRC/operator_web.py" "$WEB"
install -o root -g root -m 0755 "$SRC/operator_broker.py" "$BROKER"
for p in configuration.html configuration.js configuration.css portal-session.js; do
    install -o root -g root -m 0644 "$SRC/static/$p" "$STATIC/$p"
done
install -o root -g root -m 0644 "$SRC/deploy/arena76-operator.service" "$UNIT"
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-443.nginx" "$SITE"
nginx -t
systemctl daemon-reload
systemctl restart "$AS" "$OS"
for i in $(seq 1 15); do
    if test -S /run/arena76-portal-auth/auth.sock && test -S /run/arena76-operator/api.sock; then break; fi
    sleep 1
done
systemctl reload nginx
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
signer=create_app(db,secret).session_interface.get_signing_serializer(create_app(db,secret))
users=json.loads(db.read_text())["users"]
base="https://192.168.1.205"
opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile="/etc/arena76/operator-tls/ca.crt")))
def call(scope,path,payload=None,csrf=True):
    token=secrets.token_urlsafe(32)
    session={"username":scope,"csrf_token":token,"_permanent":True}
    if scope=="viewer": session["observer"]=True
    else: session["revision"]=account_revision(secret,scope,users[scope])
    headers={"Cookie":"arena76_session="+signer.dumps(session)}
    if payload is not None:
        headers.update({"Origin":base,"X-Arena-Action":"1","Content-Type":"application/json"})
        if csrf: headers["X-CSRF-Token"]=token
    req=Request(base+path,headers=headers,data=None if payload is None else json.dumps(payload).encode())
    for attempt in range(5 if payload is None else 1):
        try:
            with opener.open(req,timeout=15) as r:
                return r.status,r.read(1024*1024)
        except HTTPError as e:
            code=e.code
            e.close()
            if payload is None and code in (429,502,503,504) and attempt<4:
                time.sleep(1)
                continue
            return code,b""
for _ in range(12):
    code,_=call("admin","/configuration")
    if code==200: break
    time.sleep(1)
assert code==200,("Configuration page",code)
code,body=call("admin","/api/encoding")
assert code==200,("encoding list",code)
items=json.loads(body)["items"]
assert [i["camera"] for i in items]==list(range(1,9))
print("admin Configuration HTTP 200",flush=True)
# Verify write access by saving the identical value; no encoder restart.
same={"op":"encoding_save","slots":[1],"bitrate":items[0]["bitrate"]}
assert call("admin","/api/encoding",same,csrf=False)[0]==403
assert call("admin","/api/encoding",{"op":"encoding_apply","slot":1,"confirm":False})[0]==400
for role in ("volleyball","curling","viewer"):
    assert call(role,"/configuration")[0]==403
    assert call(role,"/api/encoding")[0]==403
    assert call(role,"/api/encoding",same)[0]==403
    print(role,"Configuration denied",flush=True)
assert call("admin","/api/encoding",same)[0]==202
print("Save identical bitrate and CSRF checks OK (no restart)",flush=True)
PY
trap - ERR
echo "Configuration installed. No encoders or relay services restarted."
