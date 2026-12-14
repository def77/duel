"""Public Predict.fun esports schedule and binary match winner books."""
import re
import shutil
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

# Playwright objects must stay on the same thread across concurrent HTTP requests.
_worker = ThreadPoolExecutor(1)
_browser = _page = _runtime = None

class FeedError(ValueError):
    """Sanitized diagnostic suitable for the dashboard."""


def _reason(exc, stage):
    if isinstance(exc, FeedError):
        return str(exc)
    text = str(exc)
    if 'ERR_CERT' in text:
        return 'ошибка проверки сертификата TLS'
    if 'ERR_NAME_NOT_RESOLVED' in text:
        return 'не удалось определить адрес сервера (DNS)'
    if 'Executable doesn' in text:
        return 'браузер Chromium не установлен для пользователя edgeflow'
    if isinstance(exc, TimeoutError) or 'Timeout' in text:
        return stage + ' — превышено время ожидания'
    if 'Failed to fetch' in text:
        return 'GraphQL недоступен из браузера (сеть или CORS)'
    return stage + ' — ' + type(exc).__name__


def _query(query):
    global _runtime, _browser, _page
    stage = 'запуск Chromium'
    try:
        if not _page or _page.is_closed() or not _browser.is_connected():
            from playwright.sync_api import sync_playwright
            if not _runtime:
                _runtime = sync_playwright().start()
            if not _browser or not _browser.is_connected():
                binary = shutil.which('chromium')
                options = {'executable_path':binary} if binary else {'channel':'chromium'}
                _browser = _runtime.chromium.launch(timeout=10000, **options)
            _page = _browser.new_page()
            stage = 'страница киберспорта'
            _page.route('**/*', lambda r: r.continue_() if r.request.resource_type == 'document'
                        or r.request.url == 'https://graphql.predict.fun/graphql' else r.abort())
            response = _page.goto('https://predict.fun/markets/esports',wait_until='domcontentloaded',timeout=12000)
            if response and not response.ok:
                raise FeedError(f'{stage} — HTTP {response.status}')
        stage = 'GraphQL'
        result = _page.evaluate("""async query => {
            const res = await fetch('https://graphql.predict.fun/graphql', {
                method:'POST', headers:{'Content-Type':'application/json'},
                body:JSON.stringify({query}), signal:AbortSignal.timeout(7000)})
            return {status:res.status, body:res.ok ? await res.json().catch(()=>null) : null}
        }""", query)
        if result['status'] != 200:
            raise FeedError(f"GraphQL — HTTP {result['status']}")
        body = result['body']
        if not isinstance(body,dict) or not isinstance(body.get('data'),dict):
            raise FeedError('GraphQL — ответ без данных')
        return body['data']
    except Exception as exc:
        # A failed navigation or expired page must not poison future polls.
        if query == SCHEDULE or stage != 'GraphQL':
            page, _page = _page, None
            if page:
                try: page.close()
                except Exception: pass
        raise FeedError(_reason(exc,stage)) from exc


def _request(query,timeout):
    pending = _worker.submit(_query,query)
    try:
        return pending.result(timeout=timeout)
    except TimeoutError as exc:
        pending.cancel()
        raise FeedError('истекло время ожидания ответа Chromium') from exc


SCHEDULE = """
query Esports {
  categories(filter:{tags:["83"],status:OPEN}, sort:STARTS_AT_ASC, pagination:{first:100}) {
    edges {node { slug title startsAt
      markets {edges {node {
        id decimalPrecision makerFeeBps takerFeeBps isTradingEnabled status feeMultiplier marketType
        outcomes {edges {node {name index}}}
      }}}
    }}
  }
  live:categories(filter:{tags:["83"],status:OPEN,isLive:true}, pagination:{first:100}) {
    edges {node {slug}}
  }
}"""

def parse(data, now):
    live = {e['node']['slug'] for e in data['live']['edges']}
    rows = {}
    for edge in data['categories']['edges']:
        c = edge['node']
        slug = c['slug']
        names = re.search(r'^.*?: (.+?) vs (.+?) \(BO[13579]\)',c['title'],re.I)
        codes = re.fullmatch(r'(cs2|dota2|val|lol|rl|codmw)-(\w+)-(\w+)-\d{4}-\d\d-\d\d',slug)
        if not names or not codes or not c.get('startsAt'): continue
        start = datetime.fromisoformat(c['startsAt'].replace('Z','+00:00')).timestamp()
        if start <= now and slug not in live: continue
        winners = [m['node'] for m in c['markets']['edges'] if m['node']['marketType']=='SPORTS_MONEYLINE']
        if len(winners)!=1: continue
        m = winners[0]
        if (m['status']!='REGISTERED' or not m['isTradingEnabled'] or m['feeMultiplier']
                or m['makerFeeBps']!=0 or not str(m['id']).isdigit()): continue
        outcomes = sorted((o['node'] for o in m['outcomes']['edges']),key=lambda o:o['index'])
        labels = [o['name'].lower() for o in outcomes]
        if [o['index'] for o in outcomes]!=[1,2] or len(set(labels))!=2 or set(labels)!=set(codes.groups()[1:]): continue
        teams = [names.group(codes.groups()[1:].index(label)+1) for label in labels]
        rows[m['id']] = dict(title=c['title'],teams=teams,slug=slug,start=start,live=slug in live,
                             predict=m['id'],tick=10**-m['decimalPrecision'],rate=m['takerFeeBps']/10000)
    return rows

def markets():
    try:
        return parse(_request(SCHEDULE,40),time.time())
    except Exception as exc:
        raise FeedError(_reason(exc,'разбор расписания')) from exc

def convert(row, data):
    if str(data['marketId'])!=row['predict']: raise ValueError('Неверный рынок')
    def levels(side, inverse):
        return [dict(price=round(1-p,8) if inverse else p,size=n) for p,n,*_ in data[side] if 0<p<1 and n>0]
    return [dict(asks=levels('bids' if inverse else 'asks',inverse),
                 bids=levels('asks' if inverse else 'bids',inverse),
                 tick_size=row['tick'],min_order_size=0,timestamp=data['updateTimestampMs'],predict=True)
            for inverse in (False,True)]

def books(row):
    query = 'query GetOrderbook {market(id:"%s"){orderbook{marketId asks bids updateTimestampMs}}}' % row['predict']
    data = _request(query,16)
    return convert(row,data['market']['orderbook'])
