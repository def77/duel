import unittest
from scanner import calculate

class Liquidity(unittest.TestCase):
    def size(self,**kwargs):
        return calculate(dict(asks=[dict(price=.6,size=100),dict(price=.4,size=10)],min_order_size=5),2,100,0,**kwargs)

    def test_partial(self):
        x=self.size(threshold=5)
        self.assertAlmostEqual(x['capacity'],10/0.775)
        self.assertAlmostEqual(x['total'],9)
        self.assertLess(x['fullRoi'],0)

    def test_cap(self):
        self.assertIsNone(self.size(limit=2))
        x=self.size(limit=3)
        self.assertAlmostEqual(x['duel'],3)
        self.assertAlmostEqual(x['capacity'],5.4)

    def test_minimum(self):
        x=calculate(dict(asks=[dict(price=.2,size=2),dict(price=.51,size=100)],min_order_size=5),2,100,0)
        self.assertEqual(x['shares'],5)
        self.assertEqual(x['levels'],2)
        self.assertAlmostEqual(x['avg'],.386)

    def test_threshold(self):
        x=calculate(dict(asks=[dict(price=.3,size=10),dict(price=.48,size=100)],min_order_size=5),2,100,0,10)
        self.assertAlmostEqual(x['roi'],10)
        self.assertAlmostEqual(x['capacity'],x['total'])
        self.assertGreater(x['slippage'],0)
