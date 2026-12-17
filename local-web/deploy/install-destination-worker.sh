#!/bin/bash
set -euo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
DST=/usr/local/lib/arena76-destination
UNIT=/etc/systemd/system/arena-destination@.service
# No automatic migration or startup of any destination.
if [ -e "$UNIT" ] && ! cmp -s "$UNIT" "$SRC/deploy/arena-destination@.service"; then
    echo "Unexpected existing destination unit"
    exit 1
fi
for file in destinations.py destination_worker.py; do
    if [ -e "$DST/$file" ] && ! cmp -s "$DST/$file" "$SRC/$file"; then
        echo "Unexpected existing worker file: $file"
        exit 1
    fi
done
timeout 10s gst-inspect-1.0 rtmp2sink >/dev/null
install -d -o root -g root -m 0755 "$DST"
install -d -o root -g root -m 0700 /etc/arena76/destinations
for file in destinations.py destination_worker.py; do
    install -o root -g root -m 0644 "$SRC/$file" "$DST/$file"
done
install -o root -g root -m 0644 "$SRC/deploy/arena-destination@.service" "$UNIT"
systemctl daemon-reload
echo "Destination worker installed. No relay started or enabled."
