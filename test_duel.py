import unittest, time
from datetime import datetime, timezone
from duel import scan
from scanner import calculate

class TestScan(unittest.TestCase):
    def setUp(self):
        now=datetime.fromtimestamp(time.time()+60,timezone.utc).isoformat()
        self.row=dict(title='A vs B',teams=['A','B'],slug='cs2-a-b',start=time.time(),live=True)
        self.event=dict(id='123',home_team='B',away_team='A',live=True,commence_time=now)
        self.market=dict(title='Match Winner',outcomes=[dict(name='1',price=2.2),dict(name='2',price=1.8)])
        self.book=dict(key='duel',last_update=datetime.now(timezone.utc).isoformat(),markets=[self.market])
        self.data={'sports':[dict(key='cs2')],'sports/cs2/events':[self.event],
                   'events/123':dict(self.event,bookmakers=[self.book])}

    def check(self):
        return scan({'x':self.row},self.data.__getitem__,lambda r,o,b:[None,None],100,'','cs2')

    def test_reverse(self):
        result=self.check()
        self.assertEqual(result['items'][0]['odds'],[1.8,2.2])
        self.assertEqual(result['credits'],17)

    def test_duplicate(self):
        self.data['sports/cs2/events'].append(self.event)
        self.assertEqual(self.check()['checked'],0)

    def test_map(self):
        self.market['title']='Map 1 Winner'
        self.assertIn('error',self.check()['items'][0])

    def test_stage(self):
        self.event['live']=False
        self.assertEqual(self.check()['found'],0)

    def test_old(self):
        self.book['last_update']='2020-01-01T00:00:00Z'
        self.assertIn('error',self.check()['items'][0])

    def test_depth(self):
        x=calculate(dict(asks=[dict(price=.4,size=10),dict(price=.5,size=10)],min_order_size=5),2,100,.05)
        self.assertAlmostEqual(x['profit'],.88)
        self.assertAlmostEqual(x['total'],9.12)
        self.assertAlmostEqual(x['fullTotal'],19.245)

    def test_alias(self):
        self.row['teams']=['Natus Vincere','Team Spirit']
        self.event.update(home_team='Spirit',away_team='NAVI')
        self.data['events/123'].update(self.event)
        self.assertEqual(self.check()['items'][0]['odds'],[1.8,2.2])
        self.event['away_team']='NAVI Junior'
        self.assertEqual(self.check()['found'],0)

    def test_multigame(self):
        self.data['sports'].extend([dict(key='dota2'),dict(key='val')])
        self.data['sports/dota2/events']=[]
        self.data['sports/val/events']=[]
        result=scan({g:dict(self.row,slug=g+'-a-b') for g in ['cs2','val','dota2']},
                    self.data.__getitem__,lambda r,o,b:[None,None],100,'','all')
        self.assertEqual(result['credits'],27)
        self.assertEqual(result['found'],1)
        self.assertEqual(result['pm'],3)

    def test_missing(self):
        self.data['sports']=[dict(key='soccer')]
        self.assertIn('каталоге',self.check()['note'])
        self.assertEqual(self.check()['credits'],2)

    def test_expired_schedule(self):
        for live in (True,False):
            self.event.update(live=live,commence_time='2020-01-01T00:00:00Z')
            result=self.check()
            self.assertEqual(result['expired'],1)
            self.assertEqual(result['credits'],7)
            self.assertIn('устарело',result['note'])
