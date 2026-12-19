#!/bin/bash
# Upgrade the installed session portal to standard HTTPS. No media restarts.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
SITE=/etc/nginx/sites-available/arena76-operator
WEB=/usr/local/lib/arena76-operator/operator_web.py
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
STATIC=/usr/local/share/arena76-operator
SERVICE=arena76-operator.service
CA=/etc/arena76/operator-tls/ca.crt
test -f "$SITE" && test -f "$WEB" && test -f "$BROKER"
grep -q 'listen 192.168.1.205:8443 ssl;' "$SITE"
grep -q 'auth_request /_arena_auth;' "$SITE"
systemctl is-active --quiet "$SERVICE"
systemctl is-active --quiet arena76-portal-auth.service
if test -n "$(ss -H -ltn 'sport = :443')"; then
    echo "Port 443 already in use. No changes made."
    ss -lntp 'sport = :443'
    exit 1
fi
# Identify the exact existing LAN monitor site, not other nginx vhosts.
matches=()
for file in /etc/nginx/sites-enabled/*; do
    if test -f "$file" &&
        grep -q 'server_name studio.arena76.top 192.168.1.205;' "$file" &&
        grep -Eq '^[[:space:]]*listen[[:space:]]+80;' "$file" &&
        grep -q 'proxy_pass http://127.0.0.1:8088;' "$file"; then
        matches+=("$(readlink -f "$file")")
    fi
done
if test "${#matches[@]}" != 1; then
    echo "Cannot uniquely identify old HTTP monitor nginx config. No changes made."
    exit 1
fi
HTTP="${matches[0]}"
test "$HTTP" != "$SITE"
nginx -t
BACKUP=$(mktemp -d /root/arena76-https443-XXXXXXXX)
cp -a "$SITE" "$BACKUP/https"
cp -a "$HTTP" "$BACKUP/http"
cp -a "$WEB" "$BROKER" "$BACKUP/"
cp -a "$STATIC/operator.js" "$BACKUP/operator.js"
printf '%s\n' "$HTTP" > "$BACKUP/http-path"
echo "Backup: $BACKUP"
rollback(){
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "Failure at line $line (exit $rc). Restoring previous portal."
    cp -a "$BACKUP/https" "$SITE"
    cp -a "$BACKUP/http" "$HTTP"
    cp -a "$BACKUP/operator_web.py" "$WEB"
    cp -a "$BACKUP/operator_broker.py" "$BROKER"
    cp -a "$BACKUP/operator.js" "$STATIC/operator.js"
    systemctl restart "$SERVICE"
    nginx -t && systemctl reload nginx
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
install -o root -g root -m 0644 "$SRC/operator_web.py" "$WEB"
install -o root -g root -m 0755 "$SRC/operator_broker.py" "$BROKER"
install -o root -g root -m 0644 "$SRC/static/operator.js" "$STATIC/operator.js"
# First make both HTTPS ports serve the portal; retire old listeners only
# after verifying the standard port, with the old site still available.
sed 's/listen 192.168.1.205:8443 ssl;/listen 192.168.1.205:8443 ssl;\n    listen 192.168.1.205:443 ssl;/' "$SRC/deploy/arena76-portal-session.nginx" > "$SITE"
nginx -t
systemctl restart "$SERVICE"
systemctl reload nginx
BASE=https://192.168.1.205
for i in $(seq 1 15); do
    code=$(curl --noproxy '*' --cacert "$CA" -s -o /dev/null -w '%{http_code}' --max-time 3 "$BASE/login") || code=000
    if test "$code" = 200; then break; fi
    sleep 1
done
echo "443 Login: HTTP $code"
test "$code" = 200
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
base="https://192.168.1.205"
def call(path,cookie=None,token=None,payload=None):
    headers={}
    if cookie: headers["Cookie"]="arena76_session="+cookie
    if payload is not None:
        headers.update({"Origin":base,"Content-Type":"application/json","X-Arena-Action":"1"})
        if token: headers["X-CSRF-Token"]=token
    req=Request(base+path,headers=headers,data=None if payload is None else json.dumps(payload).encode())
    # Retry read-only operations on transient HTTP errors, not mutations.
    read_only=payload is None or (isinstance(payload,dict) and payload.get("op")=="profile_read")
    attempts=5 if read_only else 1
    for attempt in range(attempts):
        try:
            with opener.open(req,timeout=15) as r:
                return r.status,r.read(1024*1024)
        except HTTPError as e:
            code=e.code
            body=e.read(8192)
            e.close()
            detail=""
            if code in (409,503):
                try:
                    reason=json.loads(body).get("error")
                    if reason in ("Control busy; retry","Operation not confirmed; check state",
                                  "Systemd command not confirmed; check state",
                                  "Control unavailable; check status before retrying"):
                        detail=" ("+reason+")"
                except (ValueError,TypeError,AttributeError):
                    pass
            retry=code in (429,502,503,504) or (code==409 and detail==" (Control busy; retry)")
            if read_only and retry:
                print(f"{path}: HTTP {code}{detail}, attempt {attempt+1}/{attempts}",flush=True)
                if attempt+1<attempts:
                    time.sleep(0.8)
                    continue
            return code,b""
assert call("/api/operator")[0]==401
assert call("/api/status")[0]==401
for user,ids in (("volleyball",list(range(1,7))),("curling",[7,8]),("admin",list(range(1,9)))):
    token=secrets.token_urlsafe(32)
    cookie=signer.dumps({"username":user,"csrf_token":token,"_permanent":True})
    code,body=call("/api/operator",cookie)
    print(user,"GET /api/operator:",code,flush=True)
    assert code==200,(user,code)
    data=json.loads(body)
    assert data["ok"] and [i["camera"] for i in data["items"]]==ids
    assert call("/monitoring",cookie)[0]==200
    assert call("/api/operator",cookie,payload={})[0]==403
    assert call("/api/operator",cookie,token,{})[0]==400
    if user!="admin":
        other=7 if user=="volleyball" else 1
        assert call("/api/operator",cookie,token,{"op":"profile_read","slot":other,"id":"current"})[0]==403
        assert call("/api/remote",cookie)[0]==403
    else:
        assert call("/api/remote",cookie)[0]==200
    for row in data["items"]:
        if row["profiles"]:
            ident=row["profiles"][0]["id"]
            code,body=call("/api/operator",cookie,token,{"op":"profile_read","slot":row["slot"],"id":ident})
            assert code==202,(user,"profile read",code)
            assert isinstance(json.loads(body)["profile"]["url"],str)
            break
    print(user,"443 roles and CSRF OK",flush=True)
PY
# Verified 443. Replace both old portal listeners with redirects.
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-443.nginx" "$SITE"
install -o root -g root -m 0644 "$SRC/deploy/studio-https-redirect.nginx" "$HTTP"
nginx -t
systemctl reload nginx
for i in $(seq 1 15); do
    a=$(curl --noproxy '*' --cacert "$CA" -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 3 https://192.168.1.205:8443/login) || a=000
    b=$(curl --noproxy '*' -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 3 http://192.168.1.205/) || b=000
    if test "$a" = "302 https://192.168.1.205/login" && test "$b" = "302 https://192.168.1.205/monitoring"; then break; fi
    sleep 1
done
echo "8443: $a"
echo "80: $b"
test "$a" = "302 https://192.168.1.205/login"
test "$b" = "302 https://192.168.1.205/monitoring"
trap - ERR
echo "Standard HTTPS ready. No media services restarted."
echo "===== LEGACY ADMIN DESTINATIONS ====="
# Do not remove the old admin service if independent destinations exist.
# Print only slot names and systemd state, never full publish URLs.
shopt -s nullglob
files=(/etc/arena76/destinations/*.json)
if (("${#files[@]}" > 0)); then
    printf 'Legacy configured slot: %s\n' "${files[@]##*/}"
    echo "8089 retained: review or migrate these independent destinations first."
else
    safe=1
    for i in $(seq 1 16); do
        state=$(systemctl show "arena-destination@$i.service" -p ActiveState --value)
        enabled=$(systemctl show "arena-destination@$i.service" -p UnitFileState --value)
        if [[ "$state" != inactive && "$state" != failed ]] || [[ "$enabled" != disabled && "$enabled" != static ]]; then
            echo "Legacy slot $i: $state / $enabled"
            safe=0
        fi
    done
    if test "$safe" = 1; then
        systemctl disable --now arena76-restream-control.service
        echo "8089 disabled; installed files retained for rollback."
    else
        echo "8089 retained: legacy relay state requires review."
    fi
fi
