import runpy
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
import telegram_bot as tg
import journal


def message(text,uid=7):
    return {'message':{'chat':dict(type='private',id=uid),'from':dict(id=uid),'text':text}}


class TelegramTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'settings.json'
        self.config=dict(uid=7,bot=42,offset=1,token='test-token')
        self.bot=tg.Bot(self.config,self.path)
        self.bot.send=Mock()
        self.s=self.bot.s
        self.now=time.time()
        self.x=dict(state='confirmed',role='taker',verifiedUntil=self.now+8,bookTime=self.now,
                    profit=.5,roi=.5,total=100,pm=49,fee=1,duel=50,shares=100.5,avg=.48756)
        self.m=dict(venue='predict',id='50',teams=['Alpha','Beta'],odds=[2,2.01],title='CS2: Alpha vs Beta',
                    slug='cs2-aa-bb',live=True,values=[self.x,None],stamp=self.now,duelPath='/cs/match-12')
        self.data=dict(items=[self.m])

    def test_expiry_and_filters(self):
        self.assertTrue(tg.signals(self.data,self.s,self.now))
        self.assertFalse(tg.signals(self.data,self.s,self.now+5))
        for k,v in [('roi',.6),('mode','0'),('minimum',101),('games',['val']),('venue','poly'),('role','maker')]:
            with patch.dict(self.s,{k:v}):
                self.assertFalse(tg.signals(self.data,self.s,self.now))
        self.x['state']='pending'
        self.assertFalse(tg.signals(self.data,self.s,self.now))
        self.s['role']='improve'
        self.x.update(state='maker',role='maker')
        signal=tg.signals(self.data,self.s,self.now)[0]
        self.assertIn('не гарантировано',tg.card(signal,'abc')[0])

    def test_owner_settings_persist(self):
        b=self.bot
        b.handle(message('/budget 500',8))
        b.send.assert_not_called()
        b.handle(message('/budget 500'))
        b.handle(message('/roi 0,75'))
        for action in ('set:role:improve','set:mode:1','game:val','game:lol','number:limit'):
            b.action(action)
        b.handle(message('30,5'))
        b.persist()
        saved=tg.Bot(self.config,self.path)
        self.assertEqual(saved.s['games'],['val','lol'])
        self.assertEqual(saved.s['mode'],'1')
        self.assertEqual(saved.s['roi'],.75)
        self.assertNotIn('test-token',self.path.read_text())
        with patch.object(tg,'local',return_value={}) as local:
            saved.scan()
            params=local.call_args.args[1]
            self.assertEqual((params['budget'],params['limit'],params['role']),(500,30.5,'improve'))

    def test_dedup_and_shared_journal(self):
        b=self.bot
        with patch.object(tg,'local',return_value=self.data):
            b.notify()
            b.notify()
        b.send.assert_called_once()
        text,buttons=b.send.call_args.args
        self.assertIn('Duel · Beta',text)
        self.assertEqual(len(buttons['inline_keyboard'][0]),2)
        action=buttons['inline_keyboard'][1][0]['callback_data']
        with patch.object(journal,'DB',self.path.with_suffix('.db')), \
             patch.object(tg,'local',side_effect=lambda path,data=None:journal.ledger(data)):
            b.action(action)
            b.action(action)
            self.assertEqual(len(journal.ledger()['rows']),1)
            b.action('close:1:1:b')
            b.action('close:1:1:a')
            self.assertEqual(tg.profit(journal.ledger()['rows'][0]),50)
            b.journal()
            self.assertIn('+0.50',b.send.call_args.args[0])

    def test_pair_only_private_code(self):
        setup=runpy.run_path(str(Path(__file__).with_name('setup-telegram.py')))
        updates=[dict(message('/start wrong',9),update_id=10),dict(message('/start hello'),update_id=11)]
        with patch.dict(setup['pair'].__globals__,telegram=Mock(side_effect=[dict(id=42,username='test'),{},updates])), \
             patch('secrets.token_urlsafe',return_value='hello'),patch('builtins.print'):
            self.assertEqual(setup['pair']('test-token')['uid'],7)
