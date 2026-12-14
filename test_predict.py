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


class PredictRecoveryTests(unittest.TestCase):
    def test_schedule_failure_recreates_page(self):
        import predict
        from unittest.mock import patch, MagicMock
        page=MagicMock()
        page.is_closed.return_value=False
        page.evaluate.return_value={'status':503,'body':None}
        browser=MagicMock()
        next_page=browser.new_page.return_value
        next_page.evaluate.return_value={'status':200,'body':{'data':{'ok':True}}}
        with patch.object(predict,'_page',page),patch.object(predict,'_browser',browser),patch.object(predict,'_runtime',MagicMock()):
            with self.assertRaisesRegex(predict.FeedError,'HTTP 503'):
                predict._query(predict.SCHEDULE)
            page.close.assert_called_once()
            self.assertIsNone(predict._page)
            self.assertTrue(predict._query(predict.SCHEDULE)['ok'])

    def test_safe_reason(self):
        import predict
        self.assertEqual(predict._reason(Exception('private'),'GraphQL'),'GraphQL — Exception')
        self.assertIn('TLS',predict._reason(Exception('net::ERR_CERT_AUTHORITY_INVALID'),'page'))

    def test_server_post_on_browser_failure(self):
        import predict
        from unittest.mock import patch, MagicMock
        page=MagicMock()
        page.is_closed.return_value=False
        page.evaluate.side_effect=Exception('Failed to fetch')
        import io
        response=io.BytesIO(b'{"data":{"ok":true}}')
        response.status=200
        with patch.object(predict,'_page',page),patch.object(predict,'_browser',MagicMock()), \
             patch.object(predict,'urlopen',return_value=response):
            self.assertTrue(predict._query(predict.SCHEDULE)['ok'])
            self.assertTrue(response.closed)

    def test_public_page_fragments_and_freshness(self):
        import predict,json
        filters=dict(tags=['83'],status='OPEN',isLive=True,marketVariants=['ESPORTS_CS2'])
        edge=dict(node=dict(slug='cs2-aa-bb-2026-12-14',status='OPEN'))
        state=dict(dataUpdatedAt=100000,data=dict(pages=[dict(edges=[edge])]))
        payload=json.dumps(dict(dehydratedAt=100000,state=state,queryKey=['categories','infinite',filters]))
        html=''.join('self.__next_f.push([1,'+json.dumps(part)+'])' for part in (payload[:11],payload[11:]))
        self.assertEqual(predict._page_events(html,True,101),[edge])
        with self.assertRaises(predict.FeedError):
            predict._page_events(html,False,101)
        with self.assertRaisesRegex(predict.FeedError,'устарело'):
            predict._page_events(html,True,191)

    def test_fallback_is_ws_only_and_recovers(self):
        import predict,realtime
        from unittest.mock import patch
        data=PredictTests()
        data.setUp()
        with patch.object(predict,'_request',side_effect=[predict.FeedError('GraphQL'),data.data]), \
             patch.object(predict,'_public_schedule',return_value=data.data),patch.object(predict.time,'time',return_value=1):
            rows,note=predict.public_catalog()
            self.assertIn('WS',note)
            self.assertTrue(rows['23']['wsOnly'])
            engine=object.__new__(realtime.Engine)
            with patch.object(realtime.predict_checks,'submit') as submit:
                engine.refresh('23',rows['23'],4)
                submit.assert_not_called()
            rows,note=predict.public_catalog()
            self.assertFalse(note)
            self.assertNotIn('wsOnly',rows['23'])
