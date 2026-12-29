"""Read-only Predict Mainnet client. The key never goes into a URL."""
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener


class APIError(ValueError):
    pass


def credential():
    directory = os.getenv('CREDENTIALS_DIRECTORY')
    if directory:
        path = Path(directory)/'predict.key'
        if path.is_file():
            return path.read_text().strip()
    return os.getenv('PREDICT_API_KEY','').strip()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


class Client:
    def __init__(self,key,base='https://api.predict.fun/v1/'):
        self.key = key
        self.base = base
        self.opener = build_opener(NoRedirect)
        self.pause = 0
        self.lock = threading.Lock()
        self.next_request = 0

    def get(self,path,**params):
        with self.lock:
            now = time.monotonic()
            if now < self.pause:
                raise APIError('API HTTP 429 — пауза')
            time.sleep(max(0,self.next_request-now))
            self.next_request = time.monotonic()+.30
        req = Request(self.base+path+'?'+urlencode(params),headers={'User-Agent':'Edgeflow/1.0','Accept':'application/json'})
        if path=='markets/orderbooks': req.add_header('Cache-Control','no-cache')
        if self.key:
            req.add_unredirected_header('x-api-key',self.key)
        try:
            with self.opener.open(req,timeout=5) as response:
                body = json.load(response)
                if path=='markets/orderbooks':
                    from freshness import response_date
                    date=response_date(response.headers)
        except HTTPError as exc:
            if exc.code == 429:
                self.pause = time.monotonic()+60
            raise APIError(f'API HTTP {exc.code}') from None
        except (OSError,ValueError):
            raise APIError('API — ошибка сети или формата ответа') from None
        if not isinstance(body,dict) or body.get('success') is not True or not isinstance(body.get('data'),list):
            raise APIError('API — некорректный ответ')
        if path=='markets/orderbooks':
            for market in body['data']: market['_date']=date
        return body

    def categories(self,tags=83):
        params = dict(first=100,status='OPEN',tagIds=tags)
        seen = set()
        for _ in range(20):
            page = self.get('categories',**params)
            yield from page['data']
            cursor = page.get('cursor')
            if not cursor or not page['data']:
                return
            if cursor in seen:
                raise APIError('API — повтор страницы')
            seen.add(cursor)
            params['after'] = cursor
        raise APIError('API — слишком много страниц')

    def books(self,ids):
        if not 1<=len(ids)<=100 or not all(str(i).isdigit() for i in ids):
            raise APIError('API — неверные ID')
        return {str(b['marketId']):b for b in self.get('markets/orderbooks',ids=','.join(map(str,ids)))['data']}


def schedule(categories,now):
    """Adapt REST to the existing strict match-winner and outcome checks."""
    events, live = [], []
    for c in categories:
        if c.get('status')!='OPEN' or not c.get('isVisible') or not c.get('startsAt'):
            continue
        try:
            start = datetime.fromisoformat(c['startsAt'].replace('Z','+00:00'))
            if not start.tzinfo or now-start.timestamp()>8*3600:
                continue
            markets = [m for m in c['markets'] if m.get('marketType')=='SPORTS_MONEYLINE']
            if len(markets)!=1:
                continue
            m = markets[0]
            if (m['tradingStatus']!='OPEN' or not m['isVisible'] or not 0<=m['feeRateBps']<=10000
                    or not 1<=m['decimalPrecision']<=8):
                continue
            outcomes = [dict(node=dict(name=o['name'],index=o['indexSet'])) for o in m['outcomes']]
            market = dict(m,id=str(m['id']),isTradingEnabled=True,feeMultiplier=m.get('feeMultiplier',False),
                          takerFeeBps=m['feeRateBps'],outcomes=dict(edges=outcomes))
            edge = dict(node=dict(slug=c['slug'],title=c['title'],startsAt=c['startsAt'],
                                  markets=dict(edges=[dict(node=market)])))
            events.append(edge)
            # REST has no isLive filter. Duel must independently report live
            # and match both teams and the scheduled start within 15 minutes.
            if start.timestamp()<=now:
                live.append(edge)
        except (KeyError,TypeError,ValueError):
            continue
    return dict(categories=dict(edges=events),live=dict(edges=live))


client = Client(credential())
