import time
import unittest
from unittest.mock import patch

import scanner
import sports


class SportTests(unittest.TestCase):
    def event(self,game='nba',teams=('Phoenix Suns','Golden State Warriors'),odds=(1.4,3.2)):
        return dict(sport_key=game,live=False,start=1000,teams=teams,odds=odds,stamp=5,duelPath='/event-1')

    def test_nba_alignment_and_ambiguity(self):
        row=dict(fixture=['Warriors','Suns'],teams=['Warriors','Suns'],game='nba',live=False,
                 title='Warriors vs. Suns',slug='nba-gsw-phx-2026-12-29',start=1000)
        def run(*events):
            return sports.match({'42':row},dict(enumerate(events)),'all','',1)['items']
        event=self.event()
        self.assertEqual(run(event)[0]['odds'],[3.2,1.4])
        self.assertFalse(run(event,event))
        self.assertFalse(run(dict(event,start=1901)))
        self.assertFalse(run(dict(event,live=True)))
        self.assertFalse(run(dict(event,teams=['Other Suns','Warriors'])))

    @patch('sports.direct.match_path',return_value='/nhl-1')
    def test_hockey_rejects_regulation(self,_):
        desc=dict(sport=4,type='match',tournament=99,scheduled=1000,competitors=[dict(name='A'),dict(name='B')])
        event=dict(desc=desc,state=dict(status=0),markets={'1':{'':{'1':{'k':2},'2':{'k':3},'3':{'k':4}}}})
        catalog=dict(tournaments={'99':dict(name='NHL')})
        def feed():return list(sports.widget({'1':event},catalog,False,1))
        self.assertFalse(feed())
        event['markets']['406']={'':{'4':{'k':1.9},'5':{'k':2.1}}}
        self.assertEqual(feed()[0]['odds'],[1.9,2.1])
        event['markets']['406']['']['4']['blocked']=True
        self.assertFalse(feed())

    def test_soccer_no_only(self):
        teams=['Arsenal FC','Liverpool']
        e=self.event('soccer',('Liverpool','Arsenal'),(2.2,3.1,3.5))
        for question,expected in [('Will Arsenal FC win on 2026-12-29?',3.1),
                                   ('Will Liverpool win on 2026-12-29?',2.2),
                                   ('Will Arsenal FC vs. Liverpool end in a draw?',3.5)]:
            labels,sel=sports.binary('soccer',teams,question,['Yes','No'])
            r=dict(game='soccer',live=False,start=1000,fixture=teams,teams=labels,
                   title=question,selection=sel,slug='epl-ars-liv-2026-12-29',rate=.02)
            item=sports.match({'1':r},{'2':e},'soccer','0',0)['items'][0]
            self.assertEqual(item['odds'],[expected,None])
            book=dict(asks=[dict(price=.5,size=500)],bids=[],timestamp=int(time.time()*1000),min_order_size=1)
            yes,no=scanner.price_books(r,[book,book],item['odds'],100,.5,None,'taker')
            self.assertIsNone(yes)
            self.assertAlmostEqual(no['shares']/no['duel'],expected)
        self.assertIsNone(sports.binary('soccer',teams,'Will X vs. Y end in a draw?',['Yes','No']))

    def test_predict_codes_and_fees(self):
        title='Warriors vs. Suns'
        m=dict(id=42,question=title,marketType='SPORTS_MONEYLINE',status='REGISTERED',
               feeRateBps=200,makerFeeBps=0,decimalPrecision=2,tradingStatus='OPEN',isVisible=True,
               outcomes=[dict(name='GSW',indexSet=2),dict(name='PHX',indexSet=1)])
        c=dict(status='OPEN',isVisible=True,startsAt='2026-12-29T22:00:00Z',tags=[dict(id=78)],
               slug='nba-gsw-phx-2026-12-29',title=title,markets=[m])
        row=sports.predict_rows([c],1)['42']
        self.assertEqual(row['teams'],['Suns','Warriors'])
        self.assertEqual(row['rate'],.02)
        m['outcomes'][0]['name']='NYK'
        self.assertFalse(sports.predict_rows([c],1))

    def test_tennis_singles(self):
        self.assertEqual(sports.name('Rodi, Christopher','tennis'),sports.name('Christopher Rodi','tennis'))
        self.assertFalse(sports.fixture('tennis','atp-a-b-2026-12-29','A/B vs. C/D'))
