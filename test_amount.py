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
