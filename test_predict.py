import unittest
from direct import match_path
from predict import parse, convert
from scanner import quote

class PredictTests(unittest.TestCase):
    def setUp(self):
        self.market=dict(id='23',status='REGISTERED',marketType='SPORTS_MONEYLINE',
            makerFeeBps=0,takerFeeBps=200,feeMultiplier=False,isTradingEnabled=True,
            decimalPrecision=2,outcomes=dict(edges=[
                dict(node=dict(name='BB',index=1)),dict(node=dict(name='AA',index=2))]))
        event=dict(slug='cs2-aa-bb-2026-12-14',title='CS2: Alpha vs Beta (BO3)',
                   startsAt='2026-12-14T12:00:00Z',markets=dict(edges=[dict(node=self.market)]))
        self.data=dict(live=dict(edges=[]),categories=dict(edges=[dict(node=event)]))

    def test_reverse_and_skip_maps(self):
        self.assertEqual(parse(self.data,0)['23']['teams'],['Beta','Alpha'])
        self.market['marketType']='SPORTS_CHILD_MONEYLINE'
        self.assertFalse(parse(self.data,0))

    def test_book_and_fees(self):
        row=parse(self.data,0)['23']
        a,b=convert(row,dict(marketId=23,updateTimestampMs=1000,asks=[[.6,20]],bids=[[.35,7]]))
        self.assertEqual(b['asks'],[dict(price=.65,size=7)])
        self.assertEqual(b['bids'],[dict(price=.4,size=20)])
        self.assertAlmostEqual(quote(a,3,100,row['rate'])['fee'],.16)
        self.assertIsNone(quote(a,3,1,row['rate'],role='maker'))
        self.assertAlmostEqual(quote(b,2,100,row['rate'],role='improve')['avg'],.41)

    def test_duel_path(self):
        cat={k:{'1':dict(slug=v)} for k,v in zip(('sports','categories','tournaments'),('cs','cs2','cup'))}
        desc=dict(sport='1',category='1',tournament='1',slug='alpha-beta')
        self.assertEqual(match_path('42',desc,cat),'/cs/cs2/cup/alpha-beta-42')
        desc['slug']='bad?path'
        self.assertIsNone(match_path('42',desc,cat))
