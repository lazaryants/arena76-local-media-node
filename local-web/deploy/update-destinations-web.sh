#!/bin/bash
set -euo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
DST=/usr/local/lib/arena76-restream-control
BROKER=/usr/local/lib/arena76-destination/destination_admin.py
RULE=/etc/sudoers.d/arena-destination-admin
DROP=/etc/systemd/system/arena76-restream-control.service.d/90-destination-admin.conf
test -d "$DST"
test "$(id -Gn arena-restream)" = arena-restream
test "$(stat -c '%u:%a' /etc/arena76/destinations)" = 0:700
cmp -s /etc/sudoers.d/arena-restream-control "$SRC/deploy/arena-restream-control.sudoers"
cmp -s /etc/systemd/system/arena76-restream-control.service "$SRC/deploy/arena76-restream-control.service"
cmp -s /usr/local/lib/arena76-destination/destinations.py "$SRC/destinations.py"
for file in "$BROKER" "$RULE" "$DROP"; do
    if [ -e "$file" ] || [ -L "$file" ]; then
        echo "Existing broker configuration; refusing initial installation: $file"
        exit 1
    fi
done
visudo -c
visudo -cf "$SRC/deploy/arena-destination-admin.sudoers"
BACKUP=$(mktemp -d /root/arena76-control-v052-XXXXXXXX)
cp -a "$DST" "$BACKUP/control"
echo "Backup: $BACKUP"
rollback() {
    rc=$?
    trap - ERR
    systemctl stop arena76-restream-control.service || true
    rm -f "$RULE" "$DROP" "$BROKER"
    cp -a "$BACKUP/control/." "$DST/"
    systemctl daemon-reload
    systemctl start arena76-restream-control.service
    echo "Control upgrade rolled back"
    exit "$rc"
}
trap rollback ERR
systemctl stop arena76-restream-control.service
install -o root -g root -m 0755 "$SRC/destination_admin.py" "$BROKER"
install -o root -g root -m 0440 "$SRC/deploy/arena-destination-admin.sudoers" "$RULE"
visudo -c
install -D -o root -g root -m 0644 "$SRC/deploy/90-destination-admin.conf" "$DROP"
for file in server.py control.py; do
    install -o root -g root -m 0644 "$SRC/$file" "$DST/$file"
done
for file in restreams.html restreams.js style.css; do
    install -o root -g root -m 0644 "$SRC/static/$file" "$DST/static/$file"
done
systemctl daemon-reload
systemctl start arena76-restream-control.service
sleep 2
curl --noproxy '*' -fsS --max-time 8 http://127.0.0.1:8089/api/restreams |
python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["version"]=="0.5.2" and d["control"] is True'
printf '{"op":"list"}' | runuser -u arena-restream -- sudo -n "$BROKER" |
python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True; print("Destination broker OK")'
trap - ERR
systemctl restart arena76-local-web.service
echo "0.5.2 installed; media services untouched"
