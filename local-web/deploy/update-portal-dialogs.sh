#!/bin/bash
# Update only the operator UI. No daemon or media service restarts.
set -Eeuo pipefail
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
REPO=$(cd "$SRC/.." && pwd)
STATIC=/usr/local/share/arena76-operator
BASE=1286addc82e25d521204d77ddada1542b93b62b0
files=(operator.css operator.js)
if command -v node >/dev/null 2>&1; then
    node --check "$SRC/static/operator.js"
fi
for file in "${files[@]}"; do
    test -f "$STATIC/$file" && test ! -L "$STATIC/$file"
    if cmp -s "$SRC/static/$file" "$STATIC/$file"; then continue; fi
    if ! git -C "$REPO" show "$BASE:local-web/static/$file" | cmp -s - "$STATIC/$file"; then
        echo "Unexpected installed file: $STATIC/$file. No changes made."
        exit 1
    fi
done
BACKUP=$(mktemp -d /root/arena76-dialogs-XXXXXXXX)
for file in "${files[@]}"; do cp -a "$STATIC/$file" "$BACKUP/"; done
echo "Backup: $BACKUP"
replace(){
    local src=$1 dest=$2 tmp
    tmp=$(mktemp "$(dirname "$dest")/.arena-dialogs-XXXXXXXX")
    install -o root -g root -m 0644 "$src" "$tmp"
    mv -fT "$tmp" "$dest"
}
rollback(){
    local rc=$?
    trap - ERR
    set +e
    echo "Update failed; restoring previous static files."
    for file in "${files[@]}"; do replace "$BACKUP/$file" "$STATIC/$file"; done
    exit "$rc"
}
trap rollback ERR
for file in "${files[@]}"; do
    replace "$SRC/static/$file" "$STATIC/$file"
    cmp "$SRC/static/$file" "$STATIC/$file"
done
trap - ERR
echo "Themed confirmations installed. Refresh the browser page."
echo "No services restarted; stream settings unchanged."
