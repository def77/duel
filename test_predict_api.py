import unittest
from unittest.mock import patch,MagicMock
from urllib.error import HTTPError

import predict
import predict_api as api
import realtime


def event():
    market=dict(id=42,marketType='SPORTS_MONEYLINE',status='REGISTERED',isVisible=True,
                tradingStatus='OPEN',makerFeeBps=0,feeRateBps=200,decimalPrecision=2,
                outcomes=[dict(name='BB',indexSet=1),dict(name='AA',indexSet=2)])
    return dict(status='OPEN',isVisible=True,slug='cs2-aa-bb-2026-12-14',
                title='CS2: Alpha vs Beta (BO3)',startsAt='2026-12-14T12:00:00Z',markets=[market])


class OfficialAPI(unittest.TestCase):
    def setUp(self):
        self.client=api.Client('test-key')

    def test_pagination_and_mapping(self):
        pages=[dict(data=[event()],cursor='next'),dict(data=[event()],cursor=None)]
        with patch.object(self.client,'get',side_effect=pages) as get,patch.object(predict.time,'time',return_value=1):
            row=predict.official(self.client)['42']
            self.assertEqual(get.call_args.kwargs['after'],'next')
            self.assertEqual(row['teams'],['Beta','Alpha'])
            self.assertEqual(row['rate'],.02)
            self.assertTrue(row['official'])
            self.assertFalse(row['live'])

    def test_filter(self):
        c=event()
        for field,bad in [('tradingStatus','CANCEL_ONLY'),('status','RESOLVED'),('marketType','SPORTS_SPREADS'),
                          ('makerFeeBps',4),('isVisible',False)]:
            with patch.dict(c['markets'][0],{field:bad}):
                self.assertFalse(predict.parse(api.schedule([c],1),1))
        self.assertFalse(predict.parse(api.schedule([c],1900000000),1900000000))

    def test_no_secret_in_url_or_error(self):
        with patch.object(self.client.opener,'open',side_effect=HTTPError('url',429,'test-key',{},None)) as call:
            for _ in range(2):
                with self.assertRaisesRegex(api.APIError,'429') as ctx:
                    self.client.books(['42'])
                self.assertNotIn('test-key',str(ctx.exception))
            self.assertEqual(call.call_count,1)
            req=call.call_args.args[0]
            self.assertEqual(req.full_url,'https://api.predict.fun/v1/markets/orderbooks?ids=42')
            self.assertEqual(req.get_header('X-api-key'),'test-key')

    def test_auth_failure_preserves_fallback(self):
        with patch.object(api,'client',self.client),patch.object(self.client,'get',side_effect=api.APIError('API HTTP 401')), \
             patch.object(predict,'public_catalog',return_value=({'1':{}},'WS')):
            rows,note=predict.catalog()
            self.assertIn('401',note)
            self.assertIn('1',rows)

    def test_batch_missing_book_clears_previous(self):
        engine=object.__new__(realtime.Engine)
        engine.targets={k:dict(predict=k,official=True,tick=.01) for k in ('42','43')}
        engine.wake=MagicMock()
        engine.http={'43':(1,'old')}
        data=dict(marketId=42,updateTimestampMs=1000,asks=[[.5,50]],bids=[[.4,10]])
        with patch.object(api.client,'books',return_value={'42':data}) as call, \
             patch.object(realtime.time,'sleep',side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                engine.batch_books()
            call.assert_called_once_with(['42','43'])
            self.assertIsNone(engine.http['43'][1])
            self.assertEqual(engine.http['42'][1][1]['asks'][0]['price'],.6)
