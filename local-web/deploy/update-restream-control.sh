#!/bin/bash
# Upgrade installed 0.5.0 control; do not restart any media service.
set -euo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
DST=/usr/local/lib/arena76-restream-control
UNIT=/etc/systemd/system/arena76-restream-control.service
RULES=/etc/sudoers.d/arena-restream-control
TOKEN=/etc/arena76/restream-control.token
test -d "$DST"
test "$(id -Gn arena-restream)" = arena-restream
test "$(getent passwd arena-restream | cut -d: -f7)" = /usr/sbin/nologin
cmp -s "$UNIT" "$SRC/deploy/arena76-restream-control.service"
if ! cmp -s "$RULES" "$SRC/deploy/arena-restream-control.v050.sudoers" &&
   ! cmp -s "$RULES" "$SRC/deploy/arena-restream-control.sudoers"; then
    echo "Unexpected current sudo rules; no changes made"
    exit 1
fi
test -f "$TOKEN" && test "$(stat -c '%u:%a' "$TOKEN")" = 0:600
visudo -cf "$SRC/deploy/arena-restream-control.sudoers"
visudo -c
BACKUP=$(mktemp -d /root/arena76-control-v051-XXXXXXXX)
cp -a "$DST" "$BACKUP/control"
cp -a "$RULES" "$BACKUP/sudoers"
echo "Backup: $BACKUP"
rollback() {
    rc=$?
    trap - ERR
    echo "Upgrade failed; restoring control files and sudoers"
    systemctl stop arena76-restream-control.service || true
    cp -a "$BACKUP/control/." "$DST/"
    cp -a "$BACKUP/sudoers" "$RULES"
    visudo -c
    systemctl start arena76-restream-control.service
    exit "$rc"
}
trap rollback ERR
systemctl stop arena76-restream-control.service
for file in server.py control.py; do
    install -o root -g root -m 0644 "$SRC/$file" "$DST/$file"
done
for file in restreams.html restreams.js style.css theme.js favicon.svg curling-two-sheets.webp padel-green-court.webp sand-waves-v2.webp; do
    install -o root -g root -m 0644 "$SRC/static/$file" "$DST/static/$file"
done
install -o root -g root -m 0440 "$SRC/deploy/arena-restream-control.sudoers" "$RULES"
visudo -c
systemctl start arena76-restream-control.service
sleep 2
systemctl is-active --quiet arena76-restream-control.service
curl --noproxy '*' -fsS --max-time 8 http://127.0.0.1:8089/api/restreams |
python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["version"]=="0.5.1" and d["control"] is True; print("Control API 0.5.1 OK")'
trap - ERR
echo "Control upgraded; token and media services unchanged"
