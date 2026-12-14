"""Pair a dedicated Telegram bot with one private chat, then install it."""
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

from telegram_bot import telegram,owner_message


def pair(token):
    me=telegram(token,'getMe')
    if telegram(token,'getWebhookInfo').get('url'):
        raise SystemExit('У бота есть webhook. Создай отдельного бота в @BotFather.')
    code=secrets.token_urlsafe(24)
    print(f"Открой ссылку только со своего аккаунта и нажми START в течение 5 минут.\n"
          f"https://t.me/{me['username']}?start={code}",flush=True)
    deadline=time.monotonic()+300
    offset=0
    while time.monotonic()<deadline:
        updates=telegram(token,'getUpdates',offset=offset,timeout=10,allowed_updates=['message','callback_query'])
        for u in updates:
            offset=u['update_id']+1
            msg=u.get('message',{})
            uid=msg.get('from',{}).get('id')
            if uid and owner_message(msg,uid) and msg.get('text')=='/start '+code:
                return dict(token=token,uid=uid,bot=me['id'],offset=u['update_id'])
    raise SystemExit('Срок ссылки истёк. Запусти настройку ещё раз.')


def main():
    if os.geteuid() or not sys.stdin.isatty():
        raise SystemExit('Запусти от root через ssh -t')
    token=getpass.getpass('Токен нового бота от @BotFather (ввод скрыт): ').strip()
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]{20,}',token):
        raise SystemExit('Неверный формат токена.')
    try:
        config=pair(token)
    except Exception:
        raise SystemExit('Проверь токен, доступ к Telegram и отсутствие другого процесса у этого бота.') from None
    directory=Path('/etc/edgeflow')
    directory.mkdir(mode=0o700,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory,mode='w',delete=False) as f:
        json.dump(config,f)
    os.replace(f.name,directory/'telegram.json')
    unit='edgeflow-telegram.service'
    subprocess.run(['install','-m','644',unit,'/etc/systemd/system/'+unit],check=True)
    for args in (['daemon-reload'],['enable',unit],['restart',unit],['is-active',unit]):
        subprocess.run(['systemctl',*args],check=True)
    print('Бот запущен. В Telegram открой /settings.')


if __name__=='__main__':
    main()
