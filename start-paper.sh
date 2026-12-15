#!/bin/bash
set -euo pipefail
cd /opt/edgeflow/app
systemctl is-active --quiet edgeflow
install -m 644 edgeflow-paper.service /etc/systemd/system/edgeflow-paper.service
systemctl daemon-reload
systemctl enable edgeflow-paper.service
marker=$(mktemp)
trap 'unlink "$marker"' EXIT
systemctl restart edgeflow-paper.service
systemctl restart edgeflow-telegram.service
for attempt in {1..15}; do
  if [[ /var/lib/edgeflow-paper/report.txt -nt "$marker" ]]; then
    cat /var/lib/edgeflow-paper/report.txt
    exit 0
  fi
  sleep 1
done
systemctl status edgeflow-paper.service --no-pager
exit 1
