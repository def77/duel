import unittest
from direct import convert
from duel import prices

class WidgetTest(unittest.TestCase):
    def setUp(self):
        self.event=dict(desc=dict(sport='194',scheduled=1797062400,type='match',
            competitors=[dict(name='Sharper Esports'),dict(name='Fancy United Esports')]),
            state=dict(status=0),markets={'186':{'':{'5':{'k':'2.46'},'4':{'k':'1.6'}}}})

    def test_reverse(self):
        e=convert('1',self.event,False,1797044250)
        row=dict(teams=['Fancy United','Sharper Esport'],live=False)
        self.assertEqual(prices(row,e,e)[0],[2.46,1.6])

    def test_map_only(self):
        self.event['markets']['330']=self.event['markets'].pop('186')
        self.assertFalse(convert('1',self.event,False,1797044250)['bookmakers'])

    def test_suspended(self):
        self.event['markets']['186']['']['4']['suspended']=True
        self.assertFalse(convert('1',self.event,False,1797044250)['bookmakers'])

    def test_phase(self):
        self.assertIsNone(convert('1',self.event,True,1797044250))

    def test_widget_game_codes_and_series(self):
        import direct, duel, time
        for sport,code in [('134','hok'),('201','mlbb'),('128','rl')]:
            with self.subTest(sport=sport):
                now=time.time()
                self.event['desc'].update(sport=sport,scheduled=now+3600)
                e=convert('1',self.event,False,now)
                row=dict(slug=code+'-a-b',teams=['Fancy United','Sharper'],live=False,
                         title='test',start=now+3600)
                result=direct.evaluate({'1':row},{'1':e},lambda *_:[],100,'','all',[])
                self.assertEqual(result['items'][0]['odds'],[2.46,1.6])
                row['start']+=1800
                miss=direct.evaluate({'1':row},{'1':e},lambda *_:[],100,'',code,[])
                self.assertEqual(miss['found'],0)
                self.assertTrue(miss['samples'][1][1])
