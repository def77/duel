import json
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from telegram_bot import Hub
from test_subscriptions import message
from web_access import Gateway, Website, COOKIE, DAY


class WebTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h=Hub(dict(bot=22,uid=1,token='test',offset=0),Path(tmp.name))
        self.site=self.h.site=Website(self.h,'https://test.example','testbot')
        self.http=ThreadingHTTPServer(('127.0.0.1',0),Gateway)
        self.http.site=self.site
        threading.Thread(target=self.http.serve_forever,args=(.01,),daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        for uid in (2,3):
            self.assertTrue(self.h.access.redeem(uid,'guest',self.h.access.issue('7')[0]))

    def call(self,path,user=None,data=None,status=200,**headers):
        if user:
            headers.update({'Cookie':user[1],'X-Account':str(user[0])})
        headers.setdefault('Origin',self.site.origin)
        headers.update({'Content-Type':'application/json','X-Scan':'1'})
        conn=HTTPConnection('127.0.0.1',self.http.server_port,timeout=3)
        try:
            body=None if data is None else json.dumps(data)
            conn.request('GET' if body is None else 'POST',path,body,headers)
            res=conn.getresponse()
            raw=res.read()
            self.assertEqual(res.status,status,path)
            if res.getheader('Set-Cookie'):return res.getheader('Set-Cookie')
            if raw and res.getheader('Content-Type')=='application/json':return json.loads(raw)
            return raw
        finally:
            conn.close()

    def login(self,uid):
        code=self.site.issue(uid).split('#')[1]
        self.assertEqual(self.call('/auth/preview',data=dict(code=code))['uid'],uid)
        cookie=self.call('/auth/login',data=dict(code=code))
        for flag in (COOKIE,'Secure','HttpOnly','SameSite=Lax'):
            self.assertIn(flag,cookie)
        self.call('/auth/login',data=dict(code=code),status=401)
        return uid,cookie.split(';')[0]

    def test_account_palette(self):
        self.assertNotIn(b'/edge/theme.',self.call('/login'))
        for uid in (1,2):
            user=self.login(uid)
            self.call('/api/settings',user,dict(key='theme',value='lavender'))
            page=self.call('/account',user)
            self.assertLess(page.index(b'"theme": "lavender"'),page.index(b'/edge/theme.js'))
            self.assertIn(b'/edge/theme.css',page)

    def test_liquidity_preference(self):
        user=self.login(2)
        old=dict(bank=100,minSize=0,threshold=0,limit='')
        self.call('/api/settings',user,dict(key='prefs',value=old))
        for amount in (0,500,500.01):
            self.call('/api/settings',user,dict(key='prefs',value=dict(old,minLiquidity=amount)))
            self.assertEqual(self.site.settings(2)['prefs']['minLiquidity'],amount)
        for amount in (-1,True,'500',1e10):
            self.call('/api/settings',user,dict(key='prefs',value=dict(old,minLiquidity=amount)),400)
        self.assertEqual(self.site.settings(3),{})

    def test_scanner_filters(self):
        user=self.login(2)
        for key,value in [('matchStage','pre'),('lossFilter','show')]:
            self.call('/api/settings',user,dict(key=key,value=value))
            self.call('/api/settings',user,dict(key=key,value='unknown'),400)
        self.assertEqual(self.site.settings(2),dict(matchStage='pre',lossFilter='show'))
        self.assertEqual(self.site.settings(3),{})

    def test_isolation(self):
        user,other=self.login(2),self.login(3)
        self.call('/',status=303)
        self.call('/api/journal',status=401)
        for path in ('/simulator','/api/simulator.xlsx','/api/simulator','/edge/classic.html'):
            self.call(path,user,status=403)
        self.call('/api/invite',user,dict(plan='7'),403)
        self.call('/api/grant',user,dict(plan='off',uid=3,rev=1),403)
        self.call('/api/settings',user,dict(key='game',value='nba'))
        self.assertEqual(self.site.settings(2),dict(game='nba'))
        self.call('/api/settings',user,dict(key='theme',value='lavender'))
        self.assertEqual(self.site.settings(2)['theme'],'lavender')
        self.assertIn(b'"theme": "lavender"',self.call('/journal',user))
        self.call('/api/settings',user,dict(key='theme',value='unknown'),400)
        self.assertEqual(self.site.settings(3),{})
        self.call('/api/settings',user,dict(key='game',value='<tag>'),400)
        row=dict(match='A · B',market='Серия',a='Predict.fun',b='Duel',
                 sa=4020,sb=6000,oa=2600000,ob=1800000,pa=0,pb=0,
                 mode='live',status='open',when='2026-12-14T08:01')
        self.call('/api/journal',user,dict(action='save',row=row,uid=3))
        self.assertEqual(len(self.h.member(2).ledger()['rows']),1)
        self.assertEqual(self.call('/api/journal',other)['rows'],[])
        self.call('/api/journal',(3,user[1]),status=403)
        self.call('/api/journal',user,dict(action='save',row=row),403,Origin='https://other.example')
        self.call('/scan',user,dict(direct=False),403)

    def test_invite_and_revocation(self):
        owner=self.login(1)
        invite=self.call('/api/invite',owner,dict(plan='30'))
        with patch('telegram_bot.telegram',return_value={'message_id':9}) as send,patch('time.sleep'):
            self.h.dispatch(message(4,'/start '+invite['url'].split('start=')[1]))
            self.h.dispatch(message(4,'/site'))
            self.assertIn('/login#',send.call_args.kwargs['text'])
        self.assertEqual(self.h.access.users['4']['plan'],'30')
        guest=self.login(4)
        self.call('/api/grant',owner,dict(plan='off',uid=4,rev=1))
        self.call('/api/account',guest,status=401)
        self.assertFalse(self.h.access.active(4))
        self.call('/api/grant',owner,dict(plan='friend',uid=4,rev=2))
        self.call('/api/account',guest,status=401)
        self.call('/auth/logout',owner,{})
        self.call('/api/account',owner,status=401)

    def test_expiry_and_concurrent_redemption(self):
        guest=self.login(2)
        code=self.site.issue(2).split('#')[1]
        with patch('time.time',return_value=time.time()+301):
            self.assertIsNone(self.site.identify(code,'link',True))
        with patch('time.time',return_value=time.time()+8*DAY):
            self.call('/api/account',guest,status=401)
        with ThreadPoolExecutor(4) as pool:
            wins=list(pool.map(lambda _:self.site.identify(code,'link',True),range(4)))
        self.assertEqual(sum(map(bool,wins)),1)
