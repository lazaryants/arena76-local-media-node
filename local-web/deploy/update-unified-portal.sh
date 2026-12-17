#!/bin/bash
set -euo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
SITE=/etc/nginx/sites-available/arena76-operator
PASS=/etc/nginx/arena76-operator.htpasswd
ADMIN=/etc/nginx/arena76-admin.htpasswd
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
WEB=/usr/local/lib/arena76-operator/operator_web.py
STATIC=/usr/local/share/arena76-operator
test -f "$SITE" && test -f "$PASS" && test -f "$BROKER" && test -f "$WEB"
test ! -e "$ADMIN" && test ! -L "$ADMIN"
test "$(cut -d: -f1 "$PASS" | sort | tr '\n' ' ')" = "curling volleyball "
systemctl is-active --quiet arena76-operator.service
nginx -t
TMP=$(mktemp /run/arena76-admin-password-XXXXXXXX)
trap 'rm -f "$TMP"' EXIT
python3 - "$PASS" "$TMP" <<'PY'
import getpass, subprocess, sys
from pathlib import Path
hashes=[x.split(":",1)[1] for x in Path(sys.argv[1]).read_text().splitlines()]
while True:
    p=getpass.getpass("admin password: ")
    q=getpass.getpass("admin repeat password: ")
    if p!=q or len(p)<6 or any(c in p for c in "\n\r\0"):
        print("Use matching passwords of at least 6 characters; try again.")
        continue
    if any(subprocess.run(["/usr/bin/openssl","passwd","-6","-salt",h.split("$")[2],"-stdin"],input=p+"\n",text=True,capture_output=True,check=True).stdout.strip()==h for h in hashes):
        print("Choose a password distinct from both operator passwords.")
        continue
    break
h=subprocess.run(["/usr/bin/openssl","passwd","-6","-stdin"],input=p+"\n",text=True,capture_output=True,check=True).stdout.strip()
Path(sys.argv[2]).write_text("admin:"+h+"\n")
PY
BACKUP=$(mktemp -d /root/arena76-unified-XXXXXXXX)
cp -a "$SITE" "$PASS" "$BROKER" "$WEB" "$BACKUP/"
cp -a "$STATIC" "$BACKUP/static"
echo "Backup: $BACKUP"
rollback() {
    rc=$?
    trap - ERR
    echo "Restoring previous operator portal"
    systemctl stop arena76-operator.service || true
    cp -a "$BACKUP/arena76-operator" "$SITE"
    cp -a "$BACKUP/arena76-operator.htpasswd" "$PASS"
    cp -a "$BACKUP/operator_broker.py" "$BROKER"
    cp -a "$BACKUP/operator_web.py" "$WEB"
    cp -a "$BACKUP/static/." "$STATIC/"
    rm -f "$ADMIN" "$STATIC/operator-monitoring.html"
    nginx -t && systemctl reload nginx
    systemctl start arena76-operator.service
    exit "$rc"
}
# Use explicit names to avoid the nginx site's basename colliding with the static directory.
trap rollback ERR
install -o root -g www-data -m 0640 "$TMP" "$ADMIN"
cat "$TMP" >> "$PASS"
install -o root -g root -m 0755 "$SRC/operator_broker.py" "$BROKER"
install -o root -g root -m 0644 "$SRC/operator_web.py" "$WEB"
for f in operator.html operator.js operator.css operator-monitoring.html; do
    install -o root -g root -m 0644 "$SRC/static/$f" "$STATIC/$f"
done
install -o root -g root -m 0644 "$SRC/deploy/arena76-operator.nginx" "$SITE"
nginx -t
systemctl restart arena76-operator.service
sleep 1
test -S /run/arena76-operator/api.sock
for role in admin volleyball curling; do
    printf '{"op":"list","role":"%s"}' "$role" | runuser -u arena-operator -- sudo -n "$BROKER" |
    python3 -c 'import json,sys; d=json.load(sys.stdin); role=sys.argv[1]; assert d["ok"] and len(d["items"])=={"admin":8,"volleyball":6,"curling":2}[role]; print(role,"OK")' "$role"
done
systemctl reload nginx
trap - ERR
echo "Unified portal ready; media services unchanged."
