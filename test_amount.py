"""Cross-check modal sizing against the actual scanner pricing functions."""
import json
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from scanner import price_books, calculate, maker_quote

@unittest.skipUnless(shutil.which('node'), 'requires Node.js')
class ModalSizing(unittest.TestCase):
    def test_depth_fees_limits_and_maker(self):
        source=Path(__file__).with_name('edge').joinpath('app.js').read_text()
        functions=source[source.index('function sizeOrder'):source.index('function openCalculation')]
        cases=[]
        for venue,rate in [('poly',.05),('predict',.02)]:
            book=dict(asks=[dict(price=i/100,size=5) for i in range(40,71)],
                      bids=[dict(price=.36,size=22)],tick_size=.01,timestamp=time.time()*1000,
                      min_order_size=5,predict=venue=='predict')
            for role in ('taker','maker','improve'):
                x=price_books(dict(rate=rate),[book],[2,2],100,0,None,role)[0]
                self.assertEqual(len(x['asks']),31)
                for amount,limit in [(1,None),(35.5,None),(135,None),(1000,30),(1000,None)]:
                    ref=(calculate(book,2,amount,rate,0,limit) if role=='taker' else
                         maker_quote(book,2,amount,limit,role=='improve'))
                    cases.append((dict(x=x,odds=2,venue=venue,limit=limit),amount,ref))
        code=functions+"""
const cash=n=>n.toFixed(2)
const cases=JSON.parse(require('fs').readFileSync(0,'utf8'))
console.log(JSON.stringify(cases.map(([r,a])=>resizeOrder(r,a)?.x??null)))
"""
        results=json.loads(subprocess.check_output(['node','-e',code],input=json.dumps(cases),text=True))
        for (_,_,ref),result in zip(cases,results):
            if ref is None:
                self.assertIsNone(result)
                continue
            self.assertAlmostEqual(result['total'],ref.get('fullTotal',ref['total']))
            self.assertAlmostEqual(result['roi'],ref.get('fullRoi',ref['roi']))
            self.assertAlmostEqual(result['total'],result['pm']+result['fee']+result['duel'])
            self.assertFalse(result.get('state'))

    def test_clicked_price_and_limit(self):
        source=Path(__file__).with_name('edge').joinpath('app.js').read_text()
        functions=source[source.index('function sizeOrder'):source.index('function openCalculation')]
        code=functions+"""
const cash=n=>n.toFixed(2)
const r={odds:6,venue:'poly',x:{role:'taker',feeRate:.05,minimum:5,bestAsk:.81,
  asks:[[.81,10],[.82,30],[.83,90]],bids:[[.80,12],[.79,70]],state:'confirmed'}}
const exact=resizeOrder(r,100,.82)
const through=resizeOrder(r,100,.82,true)
const limit=resizeOrder({...r,limit:2},100,.82)
const gone=resizeOrder(r,100,.84)
const maker=resizeOrder({...r,x:{...r.x,role:'maker'}},100,.79)
console.log(JSON.stringify([exact,through,limit,gone,maker]))
"""
        exact,through,limit,gone,maker=json.loads(subprocess.check_output(['node','-e',code],text=True))
        self.assertAlmostEqual(exact['x']['avg'],.82)
        self.assertEqual(exact['x']['shares'],30)
        self.assertAlmostEqual(exact['x']['fee'],.05*.82*.18*30)
        self.assertAlmostEqual(exact['x']['duel'],5)
        self.assertEqual(exact['x']['fills'],[[.82,30]])
        self.assertEqual(through['x']['fills'],[[.81,10],[.82,30]])
        self.assertEqual(limit['x']['fills'],[[.82,12]])
        self.assertEqual(through['x']['shares'],40)
        self.assertAlmostEqual(through['x']['avg'],.8175)
        self.assertAlmostEqual(limit['x']['duel'],2)
        self.assertIsNone(gone)
        self.assertIsNone(exact['x']['state'])
        self.assertAlmostEqual(maker['x']['avg'],.79)
        self.assertEqual(maker['x']['queued'],70)
        self.assertEqual(maker['x']['fee'],0)

    def test_change_side_and_size_by_shares(self):
        source=Path(__file__).with_name('edge').joinpath('app.js').read_text()
        functions=source[source.index('function sizeOrder'):source.index('function openCalculation')]
        code=functions+"""
const cash=n=>n.toFixed(2)
const r={odds:1.88,venue:'poly',role:'taker',x:{role:'taker',feeRate:.05,minimum:5,bestAsk:.46,
  asks:[[.46,10],[.47,500]],bids:[[.45,160.17],[.44,15]],state:'confirmed',tick:.01}}
const bid=resizeOrder(r,1000,.44,false,'maker',200)
const ask=resizeOrder(bid,1000,.46,false,'taker')
const capped=resizeOrder({...r,limit:10},1000,.45,false,'maker',200)
const rejected=[
 resizeOrder(r,1000,.45,false,'maker',4.99),
 resizeOrder(r,1000,.45,false,'maker',2000000),
 resizeOrder({...r,x:{...r.x,bids:[]}},1000,.45,false,'maker'),
 resizeOrder({...r,x:{...r.x,bestAsk:.45}},1000,.45,false,'maker'),
 resizeOrder({...r,venue:'predict',x:{...r.x,minimum:0}},1000,.45,false,'maker',2)]
console.log(JSON.stringify([bid,ask,capped,rejected]))
"""
        bid,ask,capped,rejected=json.loads(subprocess.check_output(['node','-e',code],text=True))
        x=bid['x']
        self.assertEqual((x['role'],x['queued'],x['shares'],x['fee'],x['bid']),('maker',15,200,0,.45))
        self.assertAlmostEqual(x['profit'],200-88-200/1.88)
        self.assertIsNone(x['state'])
        self.assertEqual(ask['x']['role'],'taker')
        self.assertAlmostEqual(ask['x']['fee'],.05*.46*.54*10)
        self.assertAlmostEqual(capped['x']['duel'],10)
        self.assertEqual(rejected,[None]*5)

    def test_book_merges_identical_prices(self):
        book=dict(asks=[dict(price=.46,size=30)],bids=[dict(price=.45,size=n) for n in (10,15)],
                  tick_size='.01',timestamp=time.time()*1000,min_order_size=5)
        x=price_books(dict(rate=.05),[book],[2,2],100,0,None,'taker')[0]
        self.assertEqual(x['bids'],[(.45,25)])
        self.assertEqual(x['tick'],.01)
