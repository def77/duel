import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import telegram_bot as tg
from subscriptions import DAY


def message(uid,text):
    return {'message':{'chat':{'id':uid,'type':'private'},'from':{'id':uid,'username':f'user{uid}'},'text':text}}


def click(uid,action):
    msg=message(uid,'')['message']
    return {'callback_query':{'message':msg,'id':'cb','data':action,'from':msg['from']}}


class Subscribers(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.config=dict(uid=1,token='test',bot=2,offset=1)
        self.h=tg.Hub(self.config,self.root)
        self.a=self.h.access
        mock=patch.object(tg,'telegram',return_value={'username':'ExampleBot','message_id':9})
        self.api=mock.start()
        self.addCleanup(mock.stop)
        sleep=patch('time.sleep')
        sleep.start()
        self.addCleanup(sleep.stop)

    def enroll(self,uid,plan='friend'):
        code,_=self.a.issue(plan)
        self.h.dispatch(message(uid,'/start join_'+code))
        self.assertTrue(self.a.active(uid))
        return code

    def test_owner_only_and_one_use(self):
        h=self.h
        h.dispatch(message(1,'/invite'))
        keyboard=self.api.call_args.kwargs['reply_markup']['inline_keyboard']
        self.assertEqual(len([b for row in keyboard for b in row]),5)
        h.dispatch(click(1,'admin:issue:friend'))
        url=self.api.call_args.kwargs['text'].splitlines()[-1]
        arg=url.split('?start=')[1]
        self.assertNotIn(arg[5:],self.a.path.read_text())
        group=message(7,'/start '+arg)
        group['message']['chat']['type']='group'
        h.dispatch(group)
        self.assertFalse(self.a.active(7))
        h.dispatch(message(7,'/start '+arg))
        h.dispatch(message(8,'/start '+arg))
        self.assertTrue(self.a.active(7))
        self.assertFalse(self.a.active(8))
        h.dispatch(click(7,'admin:issue:forever'))
        h.dispatch(click(7,'admin:set:7:1:off'))
        self.assertFalse(self.a.data['links'])
        self.assertTrue(self.a.active(7))
        h.dispatch(click(1,'admin:set:7:1:off'))
        self.assertFalse(self.a.active(7))
        with patch.object(tg.Bot,'ledger') as ledger:
            h.dispatch(click(7,'close:1:1:a'))
            h.dispatch(message(7,'/journal'))
            ledger.assert_not_called()

    def test_expiry_renewal_and_persistence(self):
        with patch('time.time',return_value=100):
            self.enroll(5,'7')
            self.enroll(6,'forever')
            code,_=self.a.issue('30')
        with patch('time.time',return_value=100+2*DAY):
            self.assertFalse(self.a.redeem(8,'user',code))
            self.h.dispatch(click(1,'admin:set:5:1:30'))
            self.h.dispatch(click(1,'admin:set:5:1:30'))
            self.assertEqual(self.a.users['5']['end'],100+37*DAY)
        with patch('time.time',return_value=100+37*DAY):
            hub=tg.Hub(self.config,self.root)
            self.assertFalse(hub.access.active(5))
            self.assertTrue(hub.access.active(6))
            with patch.object(tg.Bot,'notify',autospec=True) as notify:
                hub.notify()
                self.assertEqual([c.args[0].uid for c in notify.call_args_list],[1,6])
            hub.dispatch(click(1,'admin:set:5:2:90'))
            self.assertEqual(hub.access.users['5']['end'],100+127*DAY)

    def test_private_settings_journals_and_shared_scans(self):
        self.h.owner.s.update(budget=350,offset=131)
        self.h.owner.persist()
        self.enroll(7)
        self.enroll(8)
        with patch.object(tg,'local',return_value={'items':[]}) as local:
            self.h.notify()
            self.assertEqual(local.call_count,2)
            self.h.dispatch(message(7,'/budget 55'))
            self.h.dispatch(message(7,'/pause'))
            a=self.h.member(7)
            row=dict(match='Private',market='Winner',a='Predict.fun',b='Duel',mode='pre',
                     sa=1,sb=1,oa=2000000,ob=2100000,status='open',pa=0,pb=0,when='2026-12-14T11:00')
            a.ledger(dict(action='save',row=row))
            hub=tg.Hub(self.config,self.root)
            self.assertTrue(hub.member(7).s['paused'])
            self.assertEqual(hub.member(7).s['budget'],55)
            self.assertEqual(hub.member(8).s['budget'],100)
            self.assertEqual(hub.owner.s['budget'],350)
            self.assertEqual(hub.owner.s['offset'],131)
            self.assertEqual(hub.member(7).ledger()['rows'][0]['match'],'Private')
            self.assertEqual(hub.member(8).ledger()['rows'],[])
            self.assertEqual(local.call_count,2)
            hub.owner.ledger()
            local.assert_called_with('api/journal')
