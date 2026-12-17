#!/bin/bash
set -euo pipefail
export SYSTEMD_PAGER=cat
export PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
DST=/usr/local/lib/arena76-restream-control
ACCOUNT=arena-restream
SUDOERS=/etc/sudoers.d/arena-restream-control
UNIT=/etc/systemd/system/arena76-restream-control.service
TOKEN=/etc/arena76/restream-control.token

# Initial install only; refuse to replace existing privilege configuration.
for file in "$SUDOERS" "$UNIT"; do
    if [ -e "$file" ] && ! cmp -s "$file" "$SRC/deploy/$(basename "$file")"; then
        if [ "$file" = "$SUDOERS" ] && cmp -s "$file" "$SRC/deploy/arena-restream-control.sudoers"; then
            continue
        fi
        echo "Unexpected existing configuration: $file"
        exit 1
    fi
done
visudo -cf "$SRC/deploy/arena-restream-control.sudoers"
if ! id "$ACCOUNT" >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$ACCOUNT"
fi
test "$(id -Gn "$ACCOUNT")" = "$ACCOUNT"
test "$(getent passwd "$ACCOUNT" | cut -d: -f7)" = /usr/sbin/nologin
install -d -o root -g root -m 0755 "$DST" "$DST/static"
for file in server.py control.py; do
    install -o root -g root -m 0644 "$SRC/$file" "$DST/$file"
done
for file in restreams.html restreams.js style.css theme.js favicon.svg curling-two-sheets.webp padel-green-court.webp sand-waves-v2.webp; do
    install -o root -g root -m 0644 "$SRC/static/$file" "$DST/static/$file"
done
python3 - "$TOKEN" <<'PY'
import os, secrets, stat, sys
from pathlib import Path
p = Path(sys.argv[1])
if not p.exists():
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(secrets.token_urlsafe(32) + "\n")
s = p.lstat()
if not stat.S_ISREG(s.st_mode) or s.st_uid != 0 or stat.S_IMODE(s.st_mode) != 0o600:
    sys.exit("Unexpected credential owner/mode")
if len(p.read_bytes().strip()) < 40:
    sys.exit("Invalid existing credential")
PY
# Install exact sudo rules; do not expand existing privileges of arena-stream.
install -o root -g root -m 0440 "$SRC/deploy/arena-restream-control.sudoers" "$SUDOERS"
visudo -c
install -o root -g root -m 0644 "$SRC/deploy/arena76-restream-control.service" "$UNIT"
systemctl daemon-reload
systemctl enable --now arena76-restream-control.service
systemctl --no-pager show arena76-restream-control.service -p ActiveState -p MainPID -p User
echo "Control credential stored in $TOKEN (not printed)."
