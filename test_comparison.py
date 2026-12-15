import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import paper
import simlog
import telegram_bot


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        mock=patch.object(paper,'ROOT',self.root)
        mock.start()
        self.addCleanup(mock.stop)
        self.db=self.root/'comparison.sqlite3'
        self.run1=paper.Run(self.db,100,paired=True)
        self.addCleanup(self.run1.db.close)
        self.x=dict(verifiedUntil=109,state='confirmed',role='taker',profit=5,roi=5,bookTime=99,
                    minimum=1,asks=[[.45,120]],feeRate=.05,worstAsk=.45,avg=.45,shares=100)
        self.m=dict(venue='poly',id='42',title='test',teams=['a','b'],start=200,stamp=99,
                    odds=[1.9,2],slug='cs2-a-b',live=False,values=[self.x,None])
        self.data=dict(venues=dict(poly={},predict={}),items=[self.m])
        self.run1.tick(self.data,100)
        self.a=self.run1.trades['exchange:cs2-a-b']
        self.b=self.run1.trades['duel:cs2-a-b']

    def buy(self):
        self.x['bookTime']=102
        self.m['stamp']=102
        self.run1.tick(self.data,102)
        self.assertEqual(self.b['accepted'],self.a['bought'])
        self.assertEqual(self.b['finalOdds'],2)
        self.assertEqual(self.a['status'],self.b['status'])

    def test_odds_drop_after_duel(self):
        self.buy()
        self.m.update(stamp=105,odds=[1.9,1.8])
        self.x.update(bookTime=105)
        self.run1.tick(self.data,105)
        self.assertEqual(self.a['status'],'exposed')
        self.assertEqual(self.b['status'],'both')
        self.assertEqual(self.b['profit'],376)
        snap=simlog.snapshot()
        self.assertEqual(snap['info']['models']['exchange']['risk'],4624)
        self.assertEqual(snap['info']['models']['duel']['risk'],0)
        self.assertEqual(snap['info']['models']['duel']['free'],500000-9624)

    def test_book_lost_after_duel(self):
        self.buy()
        self.m.update(stamp=105)
        self.x.update(bookTime=105,asks=[[.45,2]])
        self.run1.tick(self.data,105)
        self.assertEqual(self.a['status'],'both')
        self.assertEqual(self.b['status'],'exposed')
        row=simlog.view(self.b,105)
        self.assertEqual(row['risk'],5000)
        self.assertIsNone(row['exchange'])
        self.assertEqual(row['total'],5000)
        self.assertEqual(row['duel'],5000)
        self.assertIn('Только Duel',telegram_bot.sim_text(row))
        self.assertEqual(paper.available([self.b],105),495000)
        self.assertEqual(simlog.excel_row(row)[12],2)

    def test_no_reuse_of_pre_acceptance_book(self):
        self.m.update(stamp=102)
        self.run1.tick(self.data,102)
        self.x.update(bookTime=101)
        self.run1.tick(self.data,105)
        self.assertEqual(self.b['status'],'duel')
        self.run1.tick({},115)
        self.assertEqual(self.b['status'],'exposed')

    def test_same_opportunities_separate_funds(self):
        self.buy()
        self.x.update(bookTime=105,asks=[[.44,120]])
        self.m.update(stamp=105)
        self.run1.tick(self.data,105)
        self.assertAlmostEqual(paper.metrics([self.b],105)['slip'],-1)
        self.assertEqual(len(self.run1.trades),2)
        self.assertIn('Duel → Биржа',paper.compare_report(self.run1))
        self.assertTrue(self.run1.tick(self.data,100+paper.WEEK))
        with paper.Run(self.root/'week.sqlite3',30).db as db:
            self.assertEqual(simlog.snapshot(True)['info']['start'],30)
        db.close()
        resumed=paper.Run(self.db,300,paired=True)
        self.assertEqual(resumed.info['start'],100)
        self.assertEqual(len(resumed.trades),2)
        resumed.db.close()

    def test_pre_acceptance_drop(self):
        self.m.update(stamp=102,odds=[1.9,1.7])
        self.run1.tick(self.data,102)
        self.assertEqual(self.b['status'],'price')
        self.assertEqual(paper.available([self.b],102),paper.BANK)
