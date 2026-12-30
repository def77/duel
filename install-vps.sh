#!/bin/bash
set -euo pipefail
ip=${1:-}
if ! [[ $ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || ! ip -o -4 addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fxq "$ip"; then
  echo "Укажи IPv4 этого VPS первым аргументом"; exit 1
fi
site="edgeflow-${ip//./-}.sslip.io"
mode=${2:-full}
install_scanner() {
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && $EUID == 0 ]] || { echo "Нужна Ubuntu 24.04 и root"; exit 1; }
rev=d2acb0779937f2c14aaf95d5473b91e9c132a020
base=/opt/edgeflow
if [[ $mode == --https-only ]]; then
  [[ -f $base/.edgeflow-managed && -f $base/.web-managed ]] || { echo "Не найдена установка Edgeflow"; return 1; }
  systemctl is-active --quiet edgeflow
  curl -fsS --max-time 5 http://127.0.0.1:3000/ -o /dev/null
  configure_https
  return
fi
if [[ ! -f $base/.edgeflow-managed ]]; then
  if [[ -e $base || -e /etc/systemd/system/edgeflow.service ]] || id edgeflow >/dev/null 2>&1 || ss -Hln 'sport = :3000' | grep -q .; then
    echo "Путь, пользователь или порт уже занят. Установка остановлена."; exit 1
  fi
  mkdir "$base"
  touch "$base/.edgeflow-managed"
fi
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git python3-venv curl ca-certificates openssl libatomic1
id edgeflow >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/edgeflow --shell /usr/sbin/nologin edgeflow
cd "$base"
if [[ ! -d app/.git ]]; then git clone -q https://github.com/def77/duel.git app; fi
cd app
git checkout -q --detach "$rev"
python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
.venv/bin/python -m playwright install-deps chromium
runuser -u edgeflow -- env HOME=/var/lib/edgeflow .venv/bin/python -m playwright install chromium
install -d -o edgeflow -g edgeflow -m 700 work
runuser -u edgeflow -- .venv/bin/python -m unittest discover
cat > /etc/systemd/system/edgeflow.service <<'UNIT'
[Unit]
Description=Edgeflow scanner
After=network-online.target
Wants=network-online.target
[Service]
User=edgeflow
WorkingDirectory=/opt/edgeflow/app
Environment=EDGEFLOW_HOST=127.0.0.1
Environment=HOME=/var/lib/edgeflow
ExecStart=/opt/edgeflow/app/.venv/bin/python -u scanner.py --continuous
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable edgeflow
systemctl restart edgeflow
curl --retry 8 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:3000/ -o /dev/null
systemctl is-active --quiet edgeflow
echo "Edgeflow запущен на сервере. Для доступа с Mac через SSH в новом окне выполни ssh -N -L 13000:127.0.0.1:3000 root@$ip"
for venue in poly predict; do
  curl -fsS --max-time 25 -H 'Content-Type: application/json' -H 'X-Scan: 1' -d "{\"direct\":true,\"stream\":true,\"venue\":\"$venue\",\"budget\":100,\"mode\":\"\",\"game\":\"all\"}" http://127.0.0.1:3000/scan |
  .venv/bin/python -c 'import json,sys; d=json.load(sys.stdin); print(sys.argv[1],d.get("error") or ("Совпадений: "+str(d.get("found","?"))))' "$venue" || echo "Нет ответа от $venue"
done
configure_https
}
configure_https() {
if [[ ! -e $base/.web-managed ]]; then
  if [[ -e /etc/caddy/Caddyfile ]] || ss -Hln '( sport = :80 or sport = :443 )' | grep -q .; then
    echo "Веб-сервер уже настроен. Используй SSH."; return 1
  fi
  touch "$base/.web-managed"
fi
if ! command -v caddy >/dev/null; then apt-get install -y -qq caddy; fi
if [[ ! -s /root/edgeflow-password ]]; then
  (umask 077; openssl rand -hex 16 > /root/edgeflow-password)
fi
if [[ -f /etc/systemd/system/edgeflow-telegram.service.d/site.conf ]]; then
  echo "Вход через Telegram уже настроен. Для обновления используй enable-site.sh"
  exit 0
fi
pass=$(cat /root/edgeflow-password)
# Caddy 2.6 reads a newline-terminated password.
hash=$(caddy hash-password <<<"$pass")
[[ $hash == '$2'* ]] || { echo "Не удалось создать хеш пароля"; return 1; }
cat > "$base/Caddyfile" <<CADDY
$site {
    basicauth {
        edge $hash
    }
    request_body {
        max_size 4KB
    }
    reverse_proxy 127.0.0.1:3000
}
CADDY
caddy validate --config "$base/Caddyfile"
install -m 644 "$base/Caddyfile" /etc/caddy/Caddyfile
systemctl enable --now caddy
systemctl reload caddy
for attempt in {1..30}; do
  code=$(curl --resolve "$site:443:127.0.0.1" --max-time 4 -s -o /dev/null -w '%{http_code}' "https://$site/" || true)
  if [[ $code == 401 ]] && printf 'user = "edge:%s"\n' "$pass" | curl --config - --resolve "$site:443:127.0.0.1" --max-time 5 -fsS "https://$site/" -o /dev/null; then
    echo "https://$site/   Логин edge"
    echo "Посмотреть пароль сайта: cat /root/edgeflow-password"
    return 0
  fi
  sleep 3
done
echo "HTTPS не подтверждён. Используй SSH. Проверь DNS, доступность портов 80 и 443 и journalctl -u caddy."
return 1
}
install_scanner </dev/null
