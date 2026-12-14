"""Install a validated Mainnet API key as a systemd credential on the VPS."""
import getpass
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import predict
import predict_api


def save(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,mode='w',delete=False) as f:
        f.write(data)
    os.replace(f.name,path)


def main():
    if os.geteuid() or not sys.stdin.isatty():
        raise SystemExit('Запусти от root через ssh -t')
    key = getpass.getpass('Predict.fun Mainnet API Key (ввод скрыт): ').strip()
    if not key or not key.isascii() or not key.isprintable() or ' ' in key:
        raise SystemExit('Проверь ключ. Настройки не изменены.')
    client = predict_api.Client(key)
    try:
        rows = predict.official(client)
        print('Predict.fun · API принял ключ · рынков',len(rows))
        if rows:
            books = client.books(list(rows)[:100])
            for k,book in books.items():
                predict.convert(rows[k],book)
            print('Получено стаканов',len(books))
    except predict_api.APIError as exc:
        raise SystemExit(f'{exc}. Ключ не сохранён.') from None
    except Exception:
        raise SystemExit('Ошибка формата данных Predict.fun. Ключ не сохранён.') from None
    directory = Path('/etc/edgeflow')
    directory.mkdir(mode=0o700,exist_ok=True)
    drop = Path('/etc/systemd/system/edgeflow.service.d')
    drop.mkdir(exist_ok=True)
    save(directory/'predict.key',key)
    save(drop/'predict.conf','[Service]\nLoadCredential=predict.key:/etc/edgeflow/predict.key\n')
    subprocess.run(['systemctl','daemon-reload'],check=True)
    subprocess.run(['systemctl','restart','edgeflow'],check=True)
    subprocess.run([sys.executable,'check-vps.py'],check=True)


if __name__=='__main__':
    main()
