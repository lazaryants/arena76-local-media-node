#!/usr/bin/env bash
# Run from the portal checkout. Leave its working tree and branch untouched.
set -euo pipefail
umask 077
cd "$(git rev-parse --show-toplevel)"
rev=7cf7c87fd95a861b8d76bb1c24c5ae1904ccd76e
auth=arena76-portal-auth.service
static=/usr/local/share/arena76-operator
templates=/usr/local/lib/arena76-portal-auth/templates
files=(static/operator.html static/operator-monitoring.html static/portal-login.css templates/login.html)
old=(90bdd972af3a86a1453e700b578932095e676ff8 a5ba1a27432ec73bc2a5af6daf78b47cb62c2400 e8b449866c419a35d4ec049a2bb6eb05b78fad19 c86a8eab166754a348d57ac8923f480cb1cf98d5)
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git archive "$rev" -- "${files[@]/#/local-web/}" | tar -xf - -C "$stage"
targets=()
changed=0
for i in "${!files[@]}"; do
    file=${files[i]}
    dir=${file%/*}
    dest=${!dir}/${file##*/}
    targets+=("$dest")
    [[ -f "$dest" && ! -L "$dest" ]] || { echo "Нет обычного файла $dest"; exit 1; }
    if cmp -s "$stage/local-web/$file" "$dest"; then continue; fi
    [[ $(git hash-object "$dest") == "${old[i]}" ]] || { echo "Обнаружены другие изменения в $dest. Установка отменена."; exit 1; }
    changed=1
done
if [[ ${1:-} == --check ]]; then echo "Файлы совместимы"; exit 0; fi
systemctl is-active --quiet "$auth"
check_login() {
    for attempt in {1..10}; do
        if curl -fs --max-time 3 --unix-socket /run/arena76-portal-auth/auth.sock --noproxy '*' http://localhost/login -o "$stage/login" &&
           grep -Fq 'https://vb.arena76.top/' "$stage/login"; then return 0; fi
        sleep 1
    done
    return 1
}
if ((changed)); then
    backup=$(mktemp -d /root/arena76-game-XXXXXXXX)
    echo "Резервная копия $backup"
    for dest in "${targets[@]}"; do cp -a "$dest" "$backup/"; done
    cat > "$backup/restore.sh" <<'RESTORE'
#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
cp -a operator.html operator-monitoring.html portal-login.css /usr/local/share/arena76-operator/
cp -a login.html /usr/local/lib/arena76-portal-auth/templates/
systemctl restart arena76-portal-auth.service
RESTORE
    trap 'code=$?; if ((code)); then echo "Восстановление $backup"; bash "$backup/restore.sh"; fi; rm -rf -- "$stage"; exit "$code"' EXIT
    for i in "${!files[@]}"; do
        dest=${targets[i]}
        tmp=$(mktemp "$dest.XXXXXXXX")
        install -m 0644 "$stage/local-web/${files[i]}" "$tmp"
        mv -f "$tmp" "$dest"
        cmp "$stage/local-web/${files[i]}" "$dest"
    done
    systemctl restart "$auth"
fi
check_login || { echo "Проверка страницы входа не прошла"; exit 1; }
echo "Ссылка на волейбол установлена и проверена"
