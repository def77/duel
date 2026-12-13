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
