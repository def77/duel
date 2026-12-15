import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import paper
import telegram_bot as tg


class PaperTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/'week.db'
        self.run1=paper.Run(self.path,100)
        self.addCleanup(self.run1.db.close)
        self.x=dict(verifiedUntil=109,state='confirmed',role='taker',profit=5,roi=5,bookTime=99,
                    minimum=1,asks=[[.45,120]],feeRate=.05,worstAsk=.45,shares=100)
        self.m=dict(venue='poly',id='42',title='test',teams=['a','b'],start=200,stamp=99,
                    odds=[1.9,2],slug='cs2-a-b',live=False,values=[self.x,None])
        self.data=dict(venues=dict(poly={},predict={}),items=[self.m])
        self.run1.tick(self.data,100)
        self.t=self.run1.trades['cs2-a-b']

    def buy(self):
        self.x['bookTime']=102
        self.run1.tick(self.data,102)
        self.assertEqual(self.t['status'],'duel')

    def test_wait_new_snapshot_cash_and_end(self):
        self.run1.tick(self.data,101)
        self.assertEqual(self.t['status'],'book')
        self.run1.tick(self.data,102)
        self.assertEqual(self.t['status'],'book')
        self.buy()
        self.run1.tick(self.data,104)
        self.assertEqual(self.t['status'],'duel')
        self.m['stamp']=105
        self.run1.tick(self.data,105)
        self.assertEqual(self.t['status'],'both')
        self.assertEqual(self.t['profit'],376)
        self.assertEqual(paper.available([self.t],105),500000-9624)
        self.assertEqual(paper.available([self.t],15000),500376)
        self.assertFalse(self.run1.tick(self.data,120))
        self.assertEqual(len(self.run1.trades),1)
        self.assertTrue(self.run1.tick(self.data,100+paper.WEEK))
        paper.publish(self.run1,self.root)
        self.assertIn('завершён',(self.root/'report.txt').read_text())

    def test_restart_exposure(self):
        self.buy()
        other=paper.Run(self.path,104)
        self.addCleanup(other.db.close)
        self.assertEqual(other.info['start'],100)
        self.m.update(stamp=105,odds=[1.9,1.8])
        other.tick(self.data,105)
        t=other.trades['cs2-a-b']
        self.assertEqual(t['status'],'exposed')
        self.assertEqual(paper.available([t],20000),500000-4624)
        self.assertIn('-46.24',paper.report(other))

    def test_timeout_after_buy(self):
        self.buy()
        self.run1.tick({},115)
        self.assertEqual(self.t['status'],'exposed')

    def test_depth_lost(self):
        self.x.update(asks=[[.45,10],[.46,200]],bookTime=102)
        self.run1.tick(self.data,102)
        self.assertEqual(self.t['status'],'depth')
        self.assertEqual(paper.available([self.t],105),500000)

    def test_unverified_and_budget(self):
        self.x.update(state='pending')
        self.m.update(slug='new',id=7)
        self.run1.tick(self.data,101)
        self.assertNotIn('new',self.run1.trades)
        self.x.update(state='confirmed')
        with patch.object(paper,'BANK',10000):
            self.run1.tick(self.data,101)
            self.assertEqual(self.run1.trades['new']['status'],'funds')

    def test_predict_fee_in_shares(self):
        self.m.update(venue='predict')
        self.x.update(feeRate=.02)
        q=paper.fill(self.m,0,self.x,100,.45)
        self.assertEqual(q['exchange'],4500)
        self.assertAlmostEqual(q['shares'],98)
        self.assertEqual(q['hedge'],4900)

    def test_owner_only(self):
        hub=tg.Hub(dict(uid=1,bot=2,offset=1,token='test'),self.root)
        with patch.object(hub.owner,'send') as send:
            for uid in (3,1):
                hub.dispatch({'message':{'chat':dict(type='private',id=uid),'from':dict(id=uid),'text':'/sim'}})
            send.assert_called_once()

    def test_thousand_dollar_cap_including_both_legs(self):
        self.assertEqual(paper.BANK,500000)
        self.assertEqual(paper.BUDGET,1000)
        self.assertTrue(paper.eligible(dict(exchange=45000,hedge=55000,shares=1100),2))
        self.assertFalse(paper.eligible(dict(exchange=45001,hedge=55000,shares=1100),2))
        self.assertIn('до $1000',paper.report(self.run1))
