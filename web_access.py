"""Private website gateway inside the Telegram service. Only Caddy faces the Internet."""
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import re
import secrets
from socketserver import ThreadingUnixStreamServer
import sqlite3
import threading
import time
from urllib.parse import urlsplit, parse_qsl, urlencode

import journal
from subscriptions import DAY, PLANS, describe

ROOT = Path(__file__).parent
COOKIE = '__Host-edgeflow'
TTL = 30 * DAY
ASSETS = {'app.js','theme.css','theme.js','style.css','inter.ttf','journal.js','journal.css','simulator.js','simulator.css'}
PAGES = {'/':'index.html','/journal':'edge/journal.html','/simulator':'edge/simulator.html'}


def digest(token):
    return sha256(token.encode()).hexdigest()


class Website:
    def __init__(self,hub,origin,username):
        if not re.fullmatch(r'https://[a-zA-Z0-9.-]+',origin) or not re.fullmatch(r'\w+',username):
            raise ValueError('Invalid website configuration')
        self.origin=origin
        self.bot='https://t.me/'+username+'?start='
        self.hub=hub
        self.access=hub.access
        self.owner=hub.owner.uid
        self.path=hub.root/'web.sqlite3'
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tokens(
                  hash TEXT PRIMARY KEY, kind TEXT, uid INTEGER, rev INTEGER, expires REAL);
                CREATE TABLE IF NOT EXISTS settings(
                  uid INTEGER, name TEXT, value TEXT, PRIMARY KEY(uid,name));
            """)

    def revision(self,uid):
        if uid==self.owner:
            return 0
        if self.access.active(uid):
            return self.access.users[str(uid)]['rev']

    def issue(self,uid):
        token=secrets.token_urlsafe(32)
        with self.access.lock, closing(sqlite3.connect(self.path)) as db, db:
            rev=self.revision(uid)
            if rev is None:
                raise PermissionError
            db.execute("DELETE FROM tokens WHERE expires<=? OR (kind='link' AND uid=?)",(time.time(),uid))
            db.execute("INSERT INTO tokens VALUES(?,'link',?,?,?)",(digest(token),uid,rev,time.time()+300))
        return self.origin+'/login#'+token

    def identify(self,token,kind='session',consume=False):
        if not re.fullmatch(r'[\w-]{43}',token):
            return None
        with self.access.lock, closing(sqlite3.connect(self.path)) as db, db:
            if consume:
                db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT uid,rev FROM tokens WHERE hash=? AND kind=? AND expires>?',
                           (digest(token),kind,time.time())).fetchone()
            if not row or self.revision(row[0])!=row[1]:
                return None
            if consume:
                db.execute('DELETE FROM tokens WHERE hash=?',(digest(token),))
                session=secrets.token_urlsafe(32)
                db.execute("INSERT INTO tokens VALUES(?,'session',?,?,?)",(digest(session),*row,time.time()+TTL))
                return session
            return row[0]

    def settings(self,uid,change=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            if change is not None:
                key,value=change['key'],change['value']
                choices={'matchStage':('all','pre','live'),'lossFilter':('hide','show'),
                         'theme':('graphite','lavender','white'),'venueMode':('both','poly','predict'),'role':('maker','taker','improve'),
                         'game':('all','esports',*self.hub.games)}
                if key=='prefs':
                    bounds={'bank':(1,1e6),'minSize':(0,1e9),'limit':(.01,1e6),'threshold':(0,1e5)}
                    if isinstance(value,dict) and 'minLiquidity' in value:
                        bounds['minLiquidity']=(0,1e9)
                    if not isinstance(value,dict) or value.keys()!=bounds.keys():
                        raise ValueError
                    for k,n in value.items():
                        if k=='limit' and n=='':continue
                        lo,hi=bounds[k]
                        if type(n) not in (int,float) or not lo<=n<=hi:raise ValueError
                elif value not in choices.get(key,()):
                    raise ValueError
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?,?)',(uid,key,json.dumps(value)))
            return {k:json.loads(v) for k,v in db.execute('SELECT name,value FROM settings WHERE uid=?',(uid,))}

    def account(self,uid):
        a=self.access
        with a.lock:
            if uid!=self.owner:
                return dict(uid=uid,admin=False,status=describe(a.users[str(uid)]))
            return dict(uid=uid,admin=True,status='Владелец',plans=PLANS,users=[
                dict(uid=int(k),name=v['name'],status=describe(v),active=a.active(k),rev=v['rev'])
                for k,v in reversed(list(a.users.items()))])


class Gateway(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,data,status=200,mime='application/json',headers=None):
        if not isinstance(data,bytes):
            data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','private, no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'")
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def cookie(self,value,age):
        return self.reply({'ok':True},headers={'Set-Cookie':
            f'{COOKIE}={value}; Path=/; Max-Age={age}; Secure; HttpOnly; SameSite=Lax'})

    def forward(self,path,data=None):
        # Never pass client headers, arbitrary methods, URLs or credentials to the scanner.
        with closing(HTTPConnection('127.0.0.1',3000,timeout=12)) as conn:
            conn.request('POST' if data is not None else 'GET',path,
                         None if data is None else json.dumps(data).encode(),
                         {'Content-Type':'application/json','X-Scan':'1'})
            res=conn.getresponse()
            return self.reply(res.read(),res.status,res.getheader('Content-Type','application/json'))

    def handle_site(self):
        try:
            self.route()
        except (ValueError,TypeError,KeyError,CookieError,OverflowError):
            self.reply({'error':'Проверьте параметры запроса.'},400)
        except (ConnectionResetError,BrokenPipeError):
            pass
        except Exception as exc:
            print('Edgeflow web',type(exc).__name__,flush=True)
            self.reply({'error':'Сервис временно недоступен.'},503)

    do_GET=do_POST=handle_site

    def route(self):
        site=self.server.site
        path=urlsplit(self.path).path.rstrip('/') or '/'
        post=self.command=='POST'
        denied=lambda:self.reply({'error':'Нет доступа.'},403)
        if post:
            if (self.headers.get('Origin')!=site.origin or self.headers.get('X-Scan')!='1'
                or self.headers.get('Content-Type')!='application/json'):
                return denied()
            n=int(self.headers.get('Content-Length',0))
            if not 0<n<=8192:raise ValueError
            q=json.loads(self.rfile.read(n))
            if not isinstance(q,dict):raise ValueError
        if path=='/login' and not post:
            text=(ROOT/'edge/access.html').read_text().replace('BOT_LINK',site.bot+'site')
            return self.reply(text.encode(),mime='text/html; charset=utf-8')
        if path in ('/auth/preview','/auth/login') and post:
            login=path.endswith('/login')
            value=site.identify(q['code'],'link',login)
            if not value:return self.reply({'error':'Ссылка недействительна. Отправьте /site боту ещё раз.'},401)
            return self.cookie(value,TTL) if login else self.reply({'uid':value})
        token=SimpleCookie(self.headers.get('Cookie','')).get(COOKIE)
        token=token.value if token else ''
        uid=site.identify(token)
        if uid is None:
            if not post and path in (*PAGES,'/account'):
                return self.reply(b'',303,headers={'Location':'/login'})
            return self.reply({'error':'Войдите через Telegram.'},401)
        admin=uid==site.owner
        if (post or path=='/api/journal') and self.headers.get('X-Account')!=str(uid):
            return denied()
        if path=='/auth/logout' and post:
            with closing(sqlite3.connect(site.path)) as db, db:
                db.execute('DELETE FROM tokens WHERE hash=?',(digest(token),))
            return self.cookie('',0)
        if path=='/api/account' and not post:return self.reply(site.account(uid))
        if path=='/api/settings' and post:return self.reply(site.settings(uid,q))
        if path=='/api/invite' and post and admin:
            code,until=site.access.issue(q['plan'])
            return self.reply(dict(url=site.bot+'join_'+code,until=until))
        if path=='/api/grant' and post and admin:
            if not site.access.grant(int(q['uid']),q['plan'],int(q['rev'])):
                return self.reply({'error':'Список изменился. Обновите страницу.'},409)
            return self.reply(site.account(uid))
        if path=='/api/journal':
            if admin:return self.forward(path,q if post else None)
            result=journal.ledger(q if post else None,database=site.hub.root/f'{uid}.sqlite3')
            return self.reply(result,409 if 'error' in result else 200)
        if path=='/scan' and post:
            if admin and q.get('stream') is not True:
                return self.forward(path,q)
            if q.get('direct') is not True or q.get('stream') is not True:return denied()
            fields=('direct','stream','venue','game','mode','role','budget','threshold','limit')
            return self.forward(path,{k:q[k] for k in fields if k in q})
        if post:return denied()
        if admin and path in ('/selfcheck','/markets','/compare'):
            query=urlencode(parse_qsl(urlsplit(self.path).query,max_num_fields=16))
            return self.forward(path+('?'+query if query else ''))
        if admin and path=='/edge/classic.html':
            text=(ROOT/'edge/classic.html').read_text().replace('<title>',
                f'<script>window.edgeAccount={{uid:{uid}}}</script><script src="/edge/session.js"></script><title>',1)
            return self.reply(text.encode(),mime='text/html; charset=utf-8')
        if path in ('/api/simulator','/api/simulator.xlsx') and admin:
            query=urlsplit(self.path).query
            return self.forward(path+('?'+query if query in ('life=1','legacy=1','previous=1','prematch=1') else ''))
        if path=='/account' or path in PAGES:
            if path=='/simulator' and not admin:return denied()
            text=(ROOT/('edge/access.html' if path=='/account' else PAGES[path])).read_text()
            if path=='/account':
                # Login shares this template but has no access to authenticated assets.
                text=text.replace('</head>', '<link rel="stylesheet" href="/edge/theme.css?v=1">'
                                  '<script src="/edge/theme.js?v=1"></script></head>')
            if path=='/':
                text=text.replace('app.js?v=liquidity1','app.js?v=liquidity1-access1')
                text=re.sub(r'<a class="circle" href="/edge/classic.html".*?</a>',
                            '<a class="circle" href="/account" title="Аккаунт и доступ" aria-label="Аккаунт"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2"/></svg></a>',text)
                if admin:
                    text=text.replace('<span><b id="venueFooter">','<a href="/account">Управление доступом</a><span><b id="venueFooter">')
                if not admin:
                    text=text.replace('href="/edge/classic.html">Калькулятор и DuelAPI','href="/account">Мой аккаунт')
                    text=re.sub(r'<button id="simLink".*?</button>','',text)
            if path=='/journal':
                text=text.replace('journal.js?v=2','journal.js?v=access1')
            if path=='/journal' and not admin:
                text=text.replace('href="/simulator" class="nav">Симулятор','href="/account" class="nav">Аккаунт')
            cfg=json.dumps(dict(uid=uid,admin=admin,settings=site.settings(uid))).replace('<',r'\u003c')
            text=text.replace('<head>',f'<head><script>window.edgeAccount={cfg}</script><script src="/edge/session.js"></script>',1)
            return self.reply(text.encode(),mime='text/html; charset=utf-8')
        if path in {'/edge/'+f for f in ASSETS|{'session.js'}}:
            asset=ROOT/path[1:]
            return self.reply(asset.read_bytes(),mime={'.js':'text/javascript','.css':'text/css','.ttf':'font/ttf'}[asset.suffix])
        return denied()


def start(hub,origin,username):
    site=Website(hub,origin,username)
    socket=Path('/run/edgeflow-telegram/web.sock')
    socket.unlink(missing_ok=True)
    server=ThreadingUnixStreamServer(str(socket),Gateway)
    server.site=site
    socket.chmod(0o666)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return site
