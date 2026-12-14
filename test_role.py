import unittest
from scanner import quote

class RoleTest(unittest.TestCase):
    def setUp(self):
        self.b=dict(timestamp=1000,min_order_size=5,tick_size='.01',
                    bids=[dict(price='.39',size=100),dict(price='.40',size=17)],
                    asks=[dict(price='.43',size=20)])

    def test_missing_tick(self):
        self.b.pop('tick_size')
        self.assertIsNone(quote(self.b,2,100,.05,role='maker'))
        self.assertIsNotNone(quote(self.b,2,100,.05))

    def test_fee_and_depth(self):
        x=quote(self.b,2,100,.05,role='maker')
        y=quote(self.b,2,100,.05)
        self.assertEqual(x['fee'],0)
        self.assertEqual(x['queued'],17)
        self.assertEqual(y['shares'],20)
        self.assertGreater(y['fee'],0)
        self.assertEqual(x['takerRoi'],y['roi'])
        self.assertNotIn('capacity',x)

    def test_tick(self):
        x=quote(self.b,2,100,.05,limit=10,role='improve')
        self.assertEqual((x['avg'],x['queued'],x['duel']),(.41,0,10))
        self.b['asks'][0]['price']='.41'
        self.assertEqual(quote(self.b,2,100,.05,role='improve')['avg'],.4)

    def test_unavailable(self):
        self.assertIsNone(quote(self.b,2,100,.05,limit=1,role='maker'))
        self.b['asks'][0]['price']='.40'
        self.assertIsNone(quote(self.b,2,100,.05,role='maker'))
        self.b['bids']=[]
        self.assertIsNone(quote(self.b,2,100,.05,role='maker'))
