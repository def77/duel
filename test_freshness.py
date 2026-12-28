import unittest
from unittest.mock import patch, MagicMock
from email.utils import formatdate

import freshness as f
import realtime as rt
import predict
import scanner


def pair(date):
    return [dict(asset_id=k,timestamp=10000,min_order_size=1,_date=date,
                 asks=[dict(price=.45,size=500)],bids=[dict(price=.43,size=300)])
            for k in ('a','b')]


class QuietBooks(unittest.TestCase):
    def proof(self):
        return f.checked(pair(105),(100,pair(100)),105,105.5)

    def test_expiry_and_exchange_time(self):
        books=self.proof()
        picked=f.select(None,books,106)
        self.assertEqual(picked[0]['sourceTime'],10)
        self.assertEqual(f.timestamp(picked),105)
        self.assertEqual(f.timestamp(books),10)
        with patch.object(scanner.time,'time',return_value=106):
            with self.assertRaises(ValueError):
                scanner.price_books({'rate':0},books,[2,2],100,0,None,'taker')
            vals=scanner.price_books({'rate':0},picked,[2,2],100,0,None,'taker')
            self.assertEqual(vals[0]['bookTime'],105)
        self.assertEqual(f.timestamp(f.select(None,books,115)),10)

    def test_conflict_or_new_stream_wins(self):
        for change in (dict(timestamp=11000),dict(asks=[])):
            stream=pair(None)
            stream[1].update(change)
            self.assertIs(f.select(stream,self.proof(),106),stream)

    def test_no_proof_for_changed_depth_or_cached_data(self):
        for change in (dict(asks=[]),dict(bids=[]),dict(asset_id='c'),dict(_date=100),
                       dict(timestamp=9999),dict(_date=None),dict(_date=30)):
            data=pair(105)
            data[1].update(change)
            self.assertNotIn('_checked',f.checked(data,(100,pair(100)),105,106)[0])
        for prior in [(0,None),(80,pair(80)),(100,pair(None))]:
            self.assertNotIn('_checked',f.checked(pair(105),prior,105,106)[0])

    def test_predict_batch(self):
        def read(t):
            return predict.convert(dict(predict='42',tick=.01),dict(marketId=42,asks=[[.6,20]],
                    bids=[[.4,25]],updateTimestampMs=10000,_date=t))
        books=f.checked(read(105),(100,read(100)),105,106)
        self.assertEqual(f.timestamp(f.select(None,books,106)),105)

    def test_date_guards(self):
        with patch.object(f.time,'time',return_value=105):
            h={'Date':formatdate(104,usegmt=True)}
            self.assertEqual(f.response_date(h),104)
            for extra in [{'Age':'1'},{'CF-Cache-Status':'HIT'},{'Date':'?'},{'Date':formatdate(80)}]:
                self.assertIsNone(f.response_date(h|extra))
            self.assertIsNone(f.response_date({}))

    def test_silent_subscription(self):
        conn=MagicMock()
        ws=conn.return_value.__enter__.return_value
        ws.recv.side_effect=TimeoutError
        with patch('websockets.sync.client.connect',conn),patch.object(rt.time,'monotonic',side_effect=[0,36]):
            with self.assertRaisesRegex(TimeoutError,'silent'):
                rt.subscribe('poly',{},None,lambda:False)

    def test_priority_interval(self):
        engine=object.__new__(rt.Engine)
        engine.http={'k':(100,None)}
        engine.venue='poly'
        engine.pending={'k':MagicMock()}
        with patch.object(rt.time,'time',return_value=103),patch.object(rt.checks,'submit') as submit:
            engine.refresh('k',{},5)
            submit.assert_not_called()
            engine.refresh('k',{},2)
            submit.assert_called_once()
