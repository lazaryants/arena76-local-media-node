#!/bin/bash
# Run from a pinned, fetched review commit. No media or nginx configuration changes.
set -Eeuo pipefail
export LC_ALL=C GIT_PAGER=cat SYSTEMD_PAGER=cat
umask 022
cd /opt/arena76-local-web
test "$(id -u)" = 0
exec 8>/run/lock/arena76-portal-ru.lock
flock -n 8 || { echo "Another portal update is running"; exit 1; }
base=00e7bb89f08fc9f24a55cc163226c54a1b00dcb8
ui=b41ad41b0100b8c55f3cb7736dbd711ea53a135e
auth=arena76-portal-auth.service
static=/usr/local/share/arena76-operator
templates=/usr/local/lib/arena76-portal-auth/templates
assets=(operator.html operator-monitoring.html operator.css operator.js portal-session.js configuration.html configuration.js audit.html audit.js)
pages=(login.html users.html)
shared=(style.css theme.js local.js)
die(){ echo "ERROR: $*" >&2; exit 1; }
replace_file(){
    local tmp
    tmp=$(mktemp "$(dirname "$2")/.portal-ru-XXXXXXXX") || return 1
    cp -p -- "$1" "$tmp" && mv -fT -- "$tmp" "$2" || { rm -f -- "$tmp"; return 1; }
}
restore(){
    local failed=0 f
    echo "Restoring from $backup"
    for f in "${assets[@]}"; do replace_file "$backup/static/$f" "$static/$f" || failed=1; done
    for f in "${pages[@]}"; do replace_file "$backup/templates/$f" "$templates/$f" || failed=1; done
    git switch dev/local-web || failed=1
    systemctl restart "$auth" || failed=1
    return "$failed"
}
test -z "$(git status --porcelain)" || die "Working tree is not clean"
test "$(git rev-parse refs/heads/dev/local-web)" = "$base" || die "Unexpected dev/local-web revision"
if [[ ${1:-} == --rollback ]]; then
    backup=$(dirname "$(realpath "$0")")
    [[ "$backup" == /root/arena76-portal-ru-* && -f "$backup/complete" ]] || die "Use the backup copy"
    test "$(git rev-parse HEAD)" = "$ui" || die "Unexpected current revision"
    test -z "$(git branch --show-current)" || die "Expected detached review checkout"
    restore || die "Check rollback manually"
    echo "Previous portal restored"
    exit 0
fi
test "$#" = 0 || die "Unexpected arguments"
test "$(git branch --show-current)" = dev/local-web || die "Expected dev/local-web"
systemctl is-active --quiet "$auth"
nginx -t
stage=$(mktemp -d /root/arena76-ru-check-XXXXXXXX)
changed=0
cleanup(){
    local rc=$?
    trap - EXIT HUP INT TERM
    if ((changed)); then
        echo "Update failed. Rolling back."
        restore || echo "Rollback incomplete. Inspect $backup" >&2
        rc=1
    fi
    rm -rf -- "$stage"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
git archive "$ui" local-web install | tar -xf - -C "$stage"
src=$stage/local-web
echo "===== TESTS ====="
python3 -B -c 'import flask'
timeout 100s python3 -B -m unittest discover -s "$src" 2>&1 | tee "$stage/tests.log"
grep -qx 'OK' "$stage/tests.log" || die "Incomplete portal test run"
python3 -B -m unittest discover -s "$stage/install"
if command -v node >/dev/null; then
    for f in "$src"/static/*.js; do node --check "$f"; done
    node "$src/test_remote_render.js"
    node "$src/test_portal_ru.js"
fi
check_file(){
    [[ -f "$2" && ! -L "$2" ]] || die "Missing or linked: $2"
    cmp -s "$1" "$2" || die "Unexpected installed version: $2"
}
for f in "${assets[@]}"; do check_file "local-web/static/$f" "$static/$f"; done
for f in "${pages[@]}"; do check_file "local-web/templates/$f" "$templates/$f"; done
backup=$(mktemp -d /root/arena76-portal-ru-XXXXXXXX)
echo "Backup: $backup"
mkdir "$backup/static" "$backup/templates"
for f in "${assets[@]}"; do cp -a "$static/$f" "$backup/static/"; done
for f in "${pages[@]}"; do cp -a "$templates/$f" "$backup/templates/"; done
git archive "$base" local-web/static > "$backup/checkout.tar"
install -m 0700 "$0" "$backup/restore.sh"
echo "$base" > "$backup/previous-commit"
echo "===== APPLY ====="
changed=1
git switch --detach "$ui"
for f in "${assets[@]}"; do
    install -m 0644 "$src/static/$f" "$stage/$f"
    replace_file "$stage/$f" "$static/$f"
    cmp "$src/static/$f" "$static/$f"
done
for f in "${pages[@]}"; do
    install -m 0644 "$src/templates/$f" "$stage/$f"
    replace_file "$stage/$f" "$templates/$f"
    cmp "$src/templates/$f" "$templates/$f"
done
systemctl restart "$auth"
request(){
    curl --noproxy '*' --resolve "$1:443:192.168.1.205" -sS --max-time 5 \
        -o "$stage/body" -w '%{http_code}' "https://$1/$2"
}
host=studio.arena76.top
for i in {1..20}; do
    if [[ $(request "$host" login) == 200 ]] && grep -Fq 'Вход · Arena76 Local' "$stage/body"; then break; fi
    sleep 1
done
for name in "$host" lstudio.arena76.top vstudio.arena76.top; do
    [[ $(request "$name" login) == 200 ]] || die "$name login"
    grep -Fq 'Вход · Arena76 Local' "$stage/body"
    for path in api/session api/operator api/status; do
        [[ $(request "$name" "$path") == 401 ]] || die "$name/$path expected 401"
    done
    echo "$name: login RU, anonymous API denied"
done
for f in "${shared[@]}" operator.js operator.css audit.js configuration.js portal-session.js; do
    [[ $(request "$host" "$f") == 200 ]] || die "HTTP failed: $f"
    cmp "$src/static/$f" "$stage/body"
done
systemctl is-active --quiet "$auth"
touch "$backup/complete"
changed=0
echo "Portal RU installed at $ui (detached review checkout)"
echo "Rollback: sudo bash $backup/restore.sh --rollback"
echo "No media services restarted."
