"""One writer (the Telegram polling loop), one private registry per bot owner."""
import threading
from functools import wraps
import hashlib
import json
import secrets
import time

PLANS={'friend':'Друг · бесплатно навсегда','7':'7 дней','30':'30 дней',
       '90':'90 дней','forever':'Подписка навсегда'}
DAY=86400


def date(stamp):
    return time.strftime('%d.%m.%Y %H:%M МСК',time.gmtime(stamp+10800))


def describe(user):
    if user.get('revoked'):
        return 'Доступ отключён'
    if not user['end']:
        return PLANS[user['plan']]
    return ('Истекла ' if user['end']<=time.time() else 'Подписка до ')+date(user['end'])


def serialized(method):
    @wraps(method)
    def locked(self,*args,**kwargs):
        with self.lock:
            return method(self,*args,**kwargs)
    return locked


class Access:
    def __init__(self,path):
        self.lock=threading.RLock()
        self.path=path
        self.data=json.loads(path.read_text()) if path.exists() else dict(users={},links={})

    @property
    def users(self):
        return self.data['users']

    def commit(self,data):
        tmp=self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data,ensure_ascii=False))
        tmp.replace(self.path)
        self.data=data

    @serialized
    def active(self,uid):
        user=self.users.get(str(uid))
        return bool(user and not user.get('revoked') and (not user['end'] or time.time()<user['end']))

    @serialized
    def issue(self,plan):
        if plan not in PLANS:
            raise ValueError
        now=time.time()
        code=secrets.token_urlsafe(24)
        digest=hashlib.sha256(code.encode()).hexdigest()
        links={k:v for k,v in self.data['links'].items() if v['until']>now}
        links[digest]=dict(plan=plan,until=now+DAY)
        self.commit(dict(self.data,links=links))
        return code,links[digest]['until']

    @serialized
    def redeem(self,uid,name,code):
        digest=hashlib.sha256(code.encode()).hexdigest()
        links=self.data['links'].copy()
        link=links.pop(digest,None)
        if not link or link['until']<=time.time() or self.active(uid):
            return False
        rev=self.users.get(str(uid),{}).get('rev',0)
        self.grant(uid,link['plan'],rev,name=name,links=links)
        return True

    @serialized
    def grant(self,uid,plan,rev,name=None,links=None):
        old=self.users.get(str(uid))
        if old is None and links is None:
            return False
        if old and old['rev']!=rev:
            return False
        if plan=='off':
            user=dict(old,revoked=True,rev=rev+1)
        elif plan in PLANS:
            start=max(time.time(),old['end']) if old and self.active(uid) else time.time()
            end=start+int(plan)*DAY if plan.isdigit() else 0
            user=dict(name=name or old['name'],plan=plan,end=end,rev=rev+1)
        else:
            return False
        users=dict(self.users)
        users[str(uid)]=user
        self.commit(dict(users=users,links=self.data['links'] if links is None else links))
        return True
