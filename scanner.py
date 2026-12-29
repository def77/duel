import gzip, json, time, math, re, threading
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlparse, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).parent
cache = {}
lock = threading.Lock()

def get(url,*,orderbook=False):
    req = Request(url, headers={'User-Agent':'OddsScanner/1.0','Accept-Encoding':'gzip'})
    if orderbook: req.add_header('Cache-Control','no-cache')
    with urlopen(req, timeout=7) as res:
        data = res.read()
        result=json.loads(gzip.decompress(data) if res.headers.get('Content-Encoding')=='gzip' else data)
        if orderbook:
            from freshness import response_date
            result['_date']=response_date(res.headers)
        return result

def markets():
    with lock:
        now = time.time()
        if now-cache.get('time',0)<15:
            return cache['rows']
        start = datetime.fromtimestamp(now-8*3600,timezone.utc).strftime('%Y-%m-%dT%H:00:00Z')
        base = 'https://gamma-api.polymarket.com/events?tag_slug=esports&closed=false&limit=100&order=startTime&ascending=true&start_time_min='+start
        rows = {}
        for offset in range(0,1000,100):
            events = get(base+f'&offset={offset}')
            for e in events:
                if e.get('ended') or e.get('closed'): continue
                for m in e['markets']:
                    if m.get('sportsMarketType')!='moneyline' or not m.get('acceptingOrders') or m.get('closed'): continue
                    if m['question'] != e['title'] or not re.search(r'\bBO[13579]\b',e['title'],re.I): continue
                    teams, tokens = json.loads(m['outcomes']), json.loads(m['clobTokenIds'])
                    if len(teams)!=2 or len(tokens)!=2 or any(t.lower() in ('yes','no','draw') for t in teams): continue
                    ts = datetime.fromisoformat(e['startTime'].replace('Z','+00:00')).timestamp()
                    live = bool(e.get('live'))
                    if not live and ts<=now: continue
                    fee = m.get('feeSchedule') or {}
                    if m.get('feesEnabled',True) and ('rate' not in fee or fee.get('exponent')!=1): continue
                    rows[str(m['id'])] = dict(title=e['title'], teams=teams, tokens=tokens, live=live,
                        start=ts, slug=e['slug'], minimum=float(m.get('orderMinSize') or 5), rate=float(fee.get('rate',0)), rules=m.get('description',''))
            if len(events)<100: break
        cache.update(rows=rows,time=now)
        return rows

def book(token):
    b = get('https://clob.polymarket.com/book?token_id='+token,orderbook=True)
    if b['asset_id'] != token: raise ValueError('Неверный токен')
    return b

def calculate(b, odds, budget, rate, threshold=0, limit=None):
    if not (1<odds<=1000 and 1<=budget<=1000000 and 0<=rate<1 and 0<=threshold<=100000):
        raise ValueError('Проверьте коэффициенты, порог и бюджет')
    if limit is not None and not 0<limit<=1000000:
        raise ValueError('Проверьте лимит Duel')
    minimum=max(float(b['min_order_size']),1e-8)
    cap=math.inf if limit is None else limit*odds
    prices={}
    for ask in b['asks']:
        p,n=float(ask['price']),float(ask['size'])
        if 0<p<1 and 0<n<math.inf:
            prices[p]=prices.get(p,0)+n
    shares=cost=fee=capacity=0.
    best=full=None
    hurdle=1+threshold/100
    # Profit is linear within a price level. Check endpoints, venue minima
    # and the point where average return reaches the requested threshold.
    for depth,(p,n) in enumerate(sorted(prices.items()),1):
        f=rate*min(p,1-p) if b.get('predict') else rate*p*(1-p)
        unit=p+f+1/odds
        spent=cost+fee+shares/odds
        take=min(n,(budget-spent)/unit,cap-shares)
        if take<=1e-10: break
        low=max(0.,minimum-shares,(1-cost)/p)
        points={low,take}
        if hurdle*unit>1:
            edge=(shares-hurdle*spent)/(hurdle*unit-1)
            if threshold==0 and edge>0:
                # The exact break-even point is not a profitable size.
                edge=(math.floor((spent+unit*edge)*100-1e-7)/100-spent)/unit
            points.add(edge)
        for q in sorted(points):
            if q<=0 or q<low-1e-9 or q>take+1e-9: continue
            q=min(q,take)
            size=shares+q
            total=spent+unit*q
            roi=100*(size/total-1)
            full=dict(pm=cost+p*q,fee=fee+f*q,duel=size/odds,total=total,
                      profit=size-total,roi=roi,shares=size,avg=(cost+p*q)/size,
                      bestAsk=min(prices),worstAsk=p,levels=depth)
            if roi+1e-9>=threshold and size>total+1e-9:
                capacity=max(capacity,total)
                if best is None or full['profit']>best['profit']+1e-9:
                    best=full
        shares+=take
        cost+=take*p
        fee+=take*f
        if take<n: break
    if full is None: return None
    result=best or full
    result.update(capacity=capacity,threshold=threshold,limit=limit,budget=budget,
                  fullTotal=full['total'],fullRoi=full['roi'],topSize=prices[min(prices)],
                  slippage=result['avg']-result['bestAsk'],bookTime=float(b.get('timestamp',0))/1000)
    return result

def maker_quote(b, odds, budget, limit=None, improve=False):
    """Estimate a post-only bid assuming a full fill, not executable depth."""
    from decimal import Decimal as D, ROUND_DOWN
    if not (1<odds<=1000 and 1<=budget<=1000000 and (limit is None or 0<limit<=1000000)):
        raise ValueError('Проверьте коэффициенты, лимит и бюджет')
    if not b.get('tick_size'): return None
    tick=D(str(b['tick_size']))
    bids=[(D(str(a['price'])),D(str(a['size']))) for a in b['bids'] if float(a['size'])>0]
    ask=min((D(str(a['price'])) for a in b['asks'] if float(a['size'])>0),default=None)
    if not bids or ask is None or tick<=0: return None
    bid=max(p for p,n in bids)
    if not 0<bid<ask<1 or bid%tick or ask%tick: return None
    price=bid+tick if improve and bid+tick<ask else bid
    queued=sum(n for p,n in bids if p==price)
    k=D(str(odds))
    size=D(str(budget))/(price+1/k)
    if limit is not None: size=min(size,D(str(limit))*k)
    size=size.quantize(D('0.01'),rounding=ROUND_DOWN)
    if size<D(str(b['min_order_size'])) or size<=0: return None
    pm=size*price
    if b.get('predict') and pm<1: return None
    stake=size/k
    total=pm+stake
    return dict(role='maker',pm=float(pm),duel=float(stake),fee=0,total=float(total),
                profit=float(size-total),roi=float(100*(size/total-1)),shares=float(size),
                avg=float(price),bid=float(bid),bestAsk=float(ask),queued=float(queued),
                tick=float(tick),bookTime=float(b['timestamp'])/1000)

def quote(b, odds, budget, rate, threshold=0, limit=None, role='taker'):
    if role not in ('maker','improve','taker'): raise ValueError('Выберите режим покупки')
    taker=calculate(b,odds,budget,rate,threshold,limit)
    if role=='taker':
        if taker: taker['role']='taker'
        return taker
    result=maker_quote(b,odds,budget,limit,role=='improve')
    if result:
        result['takerRoi']=taker['roi'] if taker else None
        result['takerTotal']=taker['total'] if taker else None
    return result

def compare(row, odds, budget, threshold=0, limit=None, role='taker'):
    if 'predict' in row:
        import predict
        books=predict.books(row)
    else:
        with ThreadPoolExecutor(2) as pool:
            books = list(pool.map(book,row['tokens']))
    return price_books(row,books,odds,budget,threshold,limit,role)

def price_books(row,books,odds,budget,threshold,limit,role):
    now = time.time()
    if any(not -3<=now-int(b['timestamp'])/1000<=20 for b in books):
        raise ValueError('Стакан устарел. Повторите запрос.')
    results=[]
    for i,b in enumerate(books):
        if row.get('game')=='soccer' and i==0:
            results.append(None)
            continue
        x=quote(b,odds[1-i],budget,row['rate'],threshold,limit,role)
        if x:
            x.update(feeRate=row['rate'],minimum=float(b['min_order_size']),tick=float(b.get('tick_size') or 0))
            for side in ('bids','asks'):
                levels={}
                for a in b[side]:
                    p,n=float(a['price']),float(a['size'])
                    if 0<p<1 and 0<n<math.inf:
                        levels[p]=levels.get(p,0)+n
                # One selectable row per price, including partial updates at the same price.
                x[side]=sorted(levels.items()) if side=='asks' else sorted(levels.items(),reverse=True)[:14]
        results.append(x)
    return results

def selfcheck():
    import duel
    now=time.time()
    event=dict(id='demo',home_team='Beta',away_team='Alpha',live=False,
               commence_time=datetime.fromtimestamp(now+3600,timezone.utc).isoformat())
    market=dict(title='Match Winner',outcomes=[dict(name='1',price=2),dict(name='2',price=1.8)])
    fixture={'sports':[dict(key='cs2')],'sports/cs2/events':[event],
             'events/demo':dict(event,bookmakers=[dict(key='duel',markets=[market],
                last_update=datetime.fromtimestamp(now,timezone.utc).isoformat())])}
    row=dict(slug='cs2-test',title='Alpha vs Beta',teams=['Alpha','Beta'],start=now+3600,live=False)
    def demo_compare(row,odds,budget):
        return [calculate(dict(min_order_size=5,asks=[dict(price=p,size=200)]),
                          odds[1-i],budget,0.05) for i,p in enumerate([.4,.61])]
    result={}
    try:
        sample=duel.scan({'demo':row},fixture.__getitem__,demo_compare,91.2,'','cs2')
        a,b=sample['items'][0]['values']
        result['demo']=math.isclose(a['profit'],8.8) and b['profit']<0
    except Exception:
        result['demo']=False
    try:
        rows=markets()
        result['count']=len(rows)
    except Exception:
        return result
    for r in list(rows.values())[:3]:
        try:
            values=compare(r,[2,2],100)
            if all(values):
                result['match']=r['title']
                break
        except Exception:
            continue
    return result

class Handler(BaseHTTPRequestHandler):
    def journal(self, write=False):
        import journal
        status=200
        try:
            change=None
            if write:
                if self.headers.get('Content-Type')!='application/json' or self.headers.get('X-Scan')!='1':
                    return self.send_error(403)
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8192: return self.send_error(400)
                change=json.loads(self.rfile.read(size))
                if not isinstance(change,dict): raise ValueError
            result=journal.ledger(change)
            if 'error' in result: status=409
        except (ValueError,TypeError):
            status,result=400,dict(error='Проверьте дату, площадки, суммы и коэффициенты.')
        except (OSError,journal.sqlite3.Error):
            status,result=503,dict(error='Хранилище журнала недоступно.')
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(json.dumps(result,ensure_ascii=False).encode())

    def do_POST(self):
        if self.path=='/api/journal': return self.journal(True)
        import duel, diagnostics, direct
        records={}
        q={}
        if self.path!='/scan' or self.headers.get('Content-Type')!='application/json' or self.headers.get('X-Scan')!='1':
            return self.send_error(403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=2048: return self.send_error(400)
            q=json.loads(self.rfile.read(size))
            threshold=float(q.get('threshold') or 0)
            limit=float(q['limit']) if q.get('limit') else None
            if not 0<=threshold<=100000 or (limit is not None and not 0<limit<=1000000):
                raise ValueError('Проверьте порог и лимит Duel')
            role=q.get('role','taker')
            if role not in ('taker','maker','improve'): raise ValueError('Выберите режим покупки')
            def sized(row, odds, budget):
                return compare(row,odds,budget,threshold,limit,role)
            if q.get('direct') is True:
                venue=q.get('venue','poly')
                if venue not in ('poly','predict') and not (venue=='both' and q.get('stream') is True): raise ValueError('Выберите площадку')
                if q.get('stream') is True:
                    import realtime
                    data=realtime.scan(venue,float(q['budget']),threshold,limit,role,q['game'],q['mode'])
                else:
                    import predict
                    rows=predict.markets() if venue=='predict' else markets()
                    data=direct.scan(rows,get,sized,float(q['budget']),q['mode'],q['game'])
            else:
                data=duel.scan(markets(),diagnostics.trace(duel.client(q['key'].strip()),records) if q.get('diagnose') else duel.client(q['key'].strip()),sized,float(q['budget']),q['mode'],q['game'])
            status=200
        except Exception as exc:
            status=400
            msg=str(exc) if type(exc)==ValueError and str(exc).startswith(('Duel.com','DuelAPI','Проверьте','Выберите','На выбранной','Predict.fun')) else 'Не удалось обработать ответ. Проверьте настройки и формат данных.'
            data={'error':msg}
        if isinstance(q,dict) and q.get('diagnose') is True:
            diagnostics.save(records,data,str(q.get('key','')).strip())
            data['saved']=True
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        path = urlparse(self.path)
        q = parse_qs(path.query)
        status, mime = 200, 'application/json'
        try:
            if path.path=='/api/journal': return self.journal()
            if path.path in ('/api/simulator','/api/simulator.xlsx'):
                import simlog
                snapshot=simlog.snapshot(legacy=q.get('legacy')==['1'],previous=q.get('previous')==['1'],
                                         prematch=q.get('prematch')==['1'],
                                         life=(q.get('life')==['1'] or q.get('prematch')==['1']) and not path.path.endswith('.xlsx'))
                if path.path.endswith('.xlsx'):
                    data=simlog.export(snapshot['rows'])
                    mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                else:
                    data=json.dumps(snapshot,ensure_ascii=False).encode()
            elif path.path in ('/simulator','/simulator/'):
                data=(ROOT/'edge/simulator.html').read_bytes()
                mime='text/html; charset=utf-8'
            elif path.path in ('/journal','/journal/'):
                data=(ROOT/'edge/journal.html').read_bytes()
                mime='text/html; charset=utf-8'
            elif path.path=='/':
                data = (ROOT/'index.html').read_bytes()
                mime='text/html; charset=utf-8'
            elif path.path in ('/edge/theme.js','/edge/theme.css','/edge/simulator.js','/edge/simulator.css','/edge/journal.js','/edge/journal.css','/edge/app.js','/edge/style.css','/edge/inter.ttf','/edge/classic.html','/edge/OFL.txt','/edge/LUCIDE.txt'):
                asset=ROOT/path.path[1:]
                data=asset.read_bytes()
                mime={'.js':'text/javascript','.css':'text/css','.ttf':'font/ttf','.html':'text/html; charset=utf-8','.txt':'text/plain'}[asset.suffix]
            elif path.path=='/selfcheck':
                data=json.dumps(selfcheck()).encode()
            elif path.path=='/markets':
                data=json.dumps(markets()).encode()
            elif path.path=='/compare':
                row=markets().get(q['id'][0])
                if not row or str(int(row['live']))!=q['live'][0]:
                    raise ValueError('Статус изменился. Обновите список.')
                data=json.dumps(compare(row,[float(q[k][0]) for k in ('a','b')],float(q['budget'][0]),0,float(q['limit'][0]) if 'limit' in q else None,q.get('role',['taker'])[0])).encode()
            else: return self.send_error(404)
        except Exception as exc:
            status=503
            data=json.dumps(dict(error=str(exc) if isinstance(exc,ValueError) else 'Данные недоступны. Повторите запрос.')).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(data)

if __name__=='__main__':
    import sys,os
    server=ThreadingHTTPServer((os.getenv('EDGEFLOW_HOST','0.0.0.0'),3000),Handler)
    if '--continuous' in sys.argv:
        import realtime
        realtime.start()
    server.serve_forever()
