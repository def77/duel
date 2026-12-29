#!/bin/bash
# Enable the Telegram gateway on a managed, single-site Edgeflow VPS.
set -euo pipefail
cd /opt/edgeflow/app
base=/opt/edgeflow
conf=/etc/caddy/Caddyfile
drop=/etc/systemd/system/edgeflow-telegram.service.d
sock=/run/edgeflow-telegram/web.sock
[[ $EUID = 0 && -f $base/.web-managed && -f /etc/edgeflow/telegram.json ]]
systemctl is-active --quiet edgeflow edgeflow-telegram caddy
if [[ $(ss -Hlnt4 'sport = :3000' | awk '{print $4}') != 127.0.0.1:3000 ]] || [[ -n $(ss -Hlnt6 'sport = :3000') ]]; then
    echo 'Проверьте привязку сканера к 127.0.0.1:3000'
    exit 1
fi
cmp -s "$base/Caddyfile" "$conf" || { echo 'Caddyfile изменён вручную. Установка остановлена.'; exit 1; }
site=$(awk 'NR==1 {print $1}' "$conf")
[[ $site =~ ^edgeflow-[0-9-]+\.sslip\.io$ ]]
bot=$(python3 -I - <<'PY'
import json,sys
from pathlib import Path
sys.path.append('/opt/edgeflow/app')
from telegram_bot import telegram
try:
    c=json.loads(Path('/etc/edgeflow/telegram.json').read_text())
    me=telegram(c['token'],'getMe')
    assert me['id']==c['bot'] and c['uid']>0
    print(me['username'])
except Exception:
    raise SystemExit('Не удалось подтвердить Telegram-бота.')
PY
)
[[ $bot =~ ^[a-zA-Z0-9_]+$ ]]
backup=$(mktemp -d /root/edgeflow-site.XXXXXXXX)
cp "$conf" "$backup/Caddyfile"
mkdir -p "$drop"
if [[ -f $drop/site.conf ]]; then cp "$drop/site.conf" "$backup/site.conf"; fi
cat > "$backup/new" <<EOF
$site {
    request_body {
        max_size 8KB
    }
    reverse_proxy unix/$sock
}
EOF
caddy validate --config "$backup/new" --adapter caddyfile
rollback(){
    trap - ERR
    echo "Проверка не прошла. Восстанавливаем прежнюю конфигурацию из $backup"
    install -m 644 "$backup/Caddyfile" "$conf"
    install -m 644 "$backup/Caddyfile" "$base/Caddyfile"
    if [[ -f $backup/site.conf ]]; then
        install -m 644 "$backup/site.conf" "$drop/site.conf"
    else
        mv "$drop/site.conf" "$backup/failed.conf"
    fi
    systemctl daemon-reload
    systemctl restart edgeflow-telegram
    systemctl reload caddy
    exit 1
}
cat > "$backup/drop" <<EOF
[Service]
RuntimeDirectory=edgeflow-telegram
RuntimeDirectoryMode=0755
Environment=EDGEFLOW_SITE=https://$site
Environment=EDGEFLOW_BOT_NAME=$bot
EOF
install -m 644 "$backup/drop" "$drop/site.conf"
trap rollback ERR
systemctl daemon-reload
systemctl restart edgeflow-telegram
for i in {1..20}; do
    if runuser -u caddy -- curl --max-time 2 -fs --unix-socket "$sock" http://localhost/login >/dev/null; then break; fi
    sleep .5
done
runuser -u caddy -- curl -fsS --unix-socket "$sock" http://localhost/login | grep -q "https://t.me/$bot?start=site"
install -m 644 "$backup/new" "$conf"
install -m 644 "$backup/new" "$base/Caddyfile"
systemctl reload caddy
probe(){ curl --resolve "$site:443:127.0.0.1" --max-time 5 -sS -o /dev/null -w '%{http_code}' "https://$site$1"; }
test "$(probe /login)" = 200
test "$(probe /api/journal)" = 401
test "$(probe /)" = 303
systemctl is-active --quiet edgeflow edgeflow-telegram caddy
trap - ERR
echo "Готово. Вход https://t.me/$bot?start=site"
echo "Управление https://$site/account · резервная копия $backup"
