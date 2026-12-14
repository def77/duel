import unittest
from unittest.mock import patch as mock
import realtime as rt


class FeedTest(unittest.TestCase):
    def test_suspend_resume_delete(self):
        sides={'4':{'k':'1.4'},'5':{'k':'2.2'}}
        events={'12':{'markets':{'186':{'':sides}}}}
        rt.patch(events,{'12':{'markets':{'186':{'':{'4':{'suspended':True}}}}}})
        self.assertIn('suspended',sides['4'])
        rt.patch(events,{'12':{'markets':{'186':{'':{'4':{'suspended':None,'k':'1.6'}}}}}})
        self.assertEqual(sides['4'],{'k':'1.6'})
        rt.patch(events,{'12':{'markets':{'186':None}}})
        self.assertFalse(events['12']['markets'])
        rt.patch(events,{'12':None})
        self.assertFalse(events)

    def test_book_replacement_and_removal(self):
        books={}
        minimum={'a':5}
        rt.poly_event(books,dict(asset_id='a',event_type='book',asks=[],bids=[],timestamp=1),minimum)
        initial=books['a']
        def update(t,n):
            c=dict(asset_id='a',side='SELL',price='.42',size=n)
            rt.poly_event(books,dict(event_type='price_change',timestamp=t,price_changes=[c]),minimum)
        update(2,20)
        update(3,5)
        self.assertEqual(books['a']['asks'],[dict(price='.42',size=5)])
        self.assertEqual(initial['asks'],[])
        with self.assertRaises(ValueError): update(1,2)
        update(4,0)
        self.assertFalse(books['a']['asks'])

    def test_reconnect_discards_cache(self):
        engine=object.__new__(rt.Engine)
        engine.targets={'test':{}}
        engine.venue='poly'
        engine.wake=rt.threading.Event()
        engine.online=True
        engine.stream={'test':[]}
        with mock.object(rt,'subscribe',side_effect=TimeoutError),mock.object(rt.time,'sleep',side_effect=StopIteration):
            with self.assertLogs(level='WARNING'),self.assertRaises(StopIteration):
                engine.socket()
        self.assertFalse(engine.online)
        self.assertFalse(engine.stream)


class VerificationTest(unittest.TestCase):
    def setUp(self):
        self.quote=dict(role='taker',shares=10,avg=.31,worstAsk=.32,fee=.1,roi=2,profit=.2)
        self.old={}
        self.check(100,99)

    def check(self,now,stamp,requested=None,**change):
        x=dict(self.quote,**change)
        proof=(requested,[self.quote]) if requested else None
        self.old=rt.track(self.old,[x],[1.5,2],stamp,proof,now,1)
        return x

    def test_both_legs_required(self):
        self.assertEqual(self.check(101,99,101)['state'],'pending')
        self.assertEqual(self.check(102,102,99)['state'],'pending')
        self.assertEqual(self.check(103,102,101)['state'],'confirmed')
        self.assertEqual(self.check(112,112,101)['state'],'pending')

    def test_liquidity_and_lifetime(self):
        x=self.check(102,102,101,shares=7)
        self.assertEqual(x['state'],'pending')
        self.assertEqual(x['since'],100)
        self.assertFalse(self.check(103,103,roi=.2).get('state'))
        self.assertEqual(self.check(104,104,101)['since'],104)

    def test_maker_is_never_confirmed(self):
        self.assertEqual(self.check(103,103,102,role='maker')['state'],'maker')
        self.assertFalse(self.old)
