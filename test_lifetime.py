import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import paper
import simlog


class Lifetime(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=patch.object(paper,'ROOT',Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)
        self.x=dict(verifiedUntil=150,state='confirmed',role='taker',profit=5,roi=1,bookTime=100,
                    minimum=1,asks=[[.45,120]],feeRate=.05,worstAsk=.45,avg=.45,shares=100)
        self.m=dict(venue='poly',id='42',title='Test vs B',teams=['A','B'],start=200,stamp=100,
                    odds=[1.9,2],slug='cs2-a-b',live=False,values=[self.x,None])
        self.data=dict(venues=dict(poly={},predict={}),items=[self.m])
        self.open_run(100)

    def open_run(self,t):
        self.run1=paper.Run(paper.ROOT/paper.CURRENT,t,paired=True,measure=True)
        self.addCleanup(self.run1.db.close)

    def tick(self,t,roi=1):
        self.x.update(roi=roi,bookTime=t)
        self.m.update(stamp=t)
        self.run1.tick(self.data,t)

    def rows(self):
        return simlog.snapshot(life=True)['info']['lifetimes']

    def test_return_and_restart(self):
        self.x.update(state='pending')
        self.tick(100)
        self.assertFalse(self.rows())
        self.x.update(state='confirmed')
        self.tick(101,.5)
        self.run1.db.close()
        self.open_run(102)
        self.assertEqual(self.run1.info['end'],100+paper.WEEK)
        for t in range(102,112):
            self.tick(t,2)
        self.tick(112,.49)
        self.tick(113)
        a,b=self.rows()
        self.assertEqual((a['status'],b['status'],b['peak']),('open','closed',2))
        self.assertEqual(len(self.run1.trades),2)
        self.assertEqual(paper.life_summary(self.run1.db),dict(active=1,closed=1,ten=1,median=10,interrupted=0))
        self.assertIn('10.0 с',paper.compare_report(self.run1))

    def test_missing_and_deadline(self):
        self.tick(100)
        self.run1.tick({},101)
        self.tick(102)
        self.tick(120)
        self.run1.tick({},100+paper.WEEK)
        self.assertEqual([r['status'] for r in self.rows()],['end','gap','gap'])
        self.assertIsNone(paper.life_summary(self.run1.db)['median'])

    def test_venues_and_archive(self):
        old=paper.Run(paper.ROOT/'comparison.sqlite3',30,paired=True)
        old.db.close()
        self.data['items'].append(dict(self.m,venue='predict'))
        self.tick(100)
        self.assertEqual(len(self.rows()),2)
        self.assertEqual(simlog.snapshot(previous=True)['info']['start'],30)
        self.assertTrue(simlog.snapshot()['info']['previous'])
        self.assertNotIn('lifetimes',simlog.snapshot()['info'])
