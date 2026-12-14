import asyncio, json, math, re, time, unicodedata
from datetime import datetime, timezone
from types import SimpleNamespace
from contextlib import nullcontext
from pyodide.http import pyfetch
from pyodide.ffi import create_proxy
from js import WebSocket, AbortSignal

cache={}
lock=nullcontext()
class ThreadPoolExecutor:
    # I/O is handled by asyncio. Matching is local, so no thread pool is needed.
    def __init__(self,*args): pass
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def map(self,fn,items): return map(fn,items)

async def get(url):
    response=await pyfetch(url,signal=AbortSignal.timeout(10500),cache='no-store')
    if not response.ok: raise OSError(response.status)
    return await response.json()


def norm(s):
    return ''.join(c for c in s.casefold() if c.isalnum())

def team(value):
    clean=''.join(c for c in unicodedata.normalize('NFKD',value.casefold()) if not unicodedata.combining(c))
    clean=re.sub(r'^team\s+|\s+(?:e-?sports?|gaming)$','',clean.strip())
    name=norm(clean) or norm(value)
    return {'natusvincere':'navi','natusvincerejunior':'navijunior','ninjasinpyjamas':'nip',
            'zerotenacity':'z10','fazeclan':'faze','g2esports':'g2'}.get(name,name)

games={'codmw':['callofduty','codmw','callofdutymodernwarfare'],'cs2' :['cs2','counterstrike','counterstrike2','csgo'],'dota2':['dota2'],
       'lol':['lol','leagueoflegends'],'val':['valorant','val'],'hok':['honorofkings'],
       'r6':['rainbowsix','rainbowsixsiege'],'rl':['rocketleague'],'sc2':['starcraft2','starcraftii','starcraft']}

def sport_game(s):
    for k in ('title','key','group'):
        name=norm(s.get(k) or '').removeprefix('esports').removesuffix('esports')
        for game,names in games.items():
            if name in names or name in ('counterstrikeglobaloffensive','counterstrikecs2','cs2counterstrike2') and game=='cs2': return game
    if norm(s.get('key','')) in ('esports','esport'): return '*'

def timestamp(s):
    dt=datetime.fromisoformat(s.replace('Z','+00:00'))
    if dt.tzinfo is None: raise ValueError('Нет часового пояса')
    return dt.timestamp()

def matches(row,event,game):
    code=row['slug'].split('-')[0]
    if game=='*':
        league=norm(event.get('tournament') or '')
        if not any(n in league for n in games.get(code,[])): return False
    elif code!=game: return False
    if event.get('live') is not row['live']: return False
    try:
        if abs(timestamp(event['commence_time'])-row['start'])>900: return False
    except (ValueError,TypeError,KeyError,AttributeError): return False
    teams=set(map(team,row['teams']))
    return len(teams)==2 and '' not in teams and teams=={team(event['home_team']),team(event['away_team'])}

def prices(row,event,detail):
    if str(detail.get('id'))!=str(event['id']) or detail.get('live') is not row['live']: return
    home,away=team(event['home_team']),team(event['away_team'])
    if [team(detail.get(k,'')) for k in ('home_team','away_team')]!=[home,away]: return
    options=[]
    for b in detail.get('bookmakers',[]):
        if b.get('key')!='duel' or not b.get('last_update'): continue
        stamp=timestamp(b['last_update'])
        for m in b['markets']:
            if norm(m.get('title','')) not in ('winner','matchwinner','serieswinner','winnerofthematch','matchmoneyline','moneyline','matchresult','winnerinclovertime','matchwinnerinclovertime') and m.get('key')!='h2h': continue
            if len(m['outcomes'])!=2 or m.get('suspended'): continue
            odds={}
            for o in m['outcomes']:
                name=team(o['name'])
                if name not in (home,away):
                    name={'1':home,'2':away,'home':home,'away':away}.get(name)
                if name and not o.get('suspended') and 1<float(o['price'])<=1000:
                    odds[name]=float(o['price'])
            if set(odds)=={home,away}: options.append(([odds[team(t)] for t in row['teams']],min(stamp,timestamp(m['last_update'])) if m.get('last_update') else stamp))
    if len(options)==1: return options[0]

def scan(rows,read,compare,budget,mode,game,direct=False):
    if (game!='all' and game not in games) or mode not in ('','0','1') or not 1<=budget<=1000000:
        raise ValueError('Выберите дисциплину и проверьте бюджет.')
    entries={k:r for k,r in rows.items() if (r['slug'].split('-')[0] in games if game=='all' else r['slug'].startswith(game+'-')) and (not mode or int(mode)==r['live'])}
    if not entries: raise ValueError('На выбранной площадке нет подходящих матчей.')
    sports=[s for s in read('sports') if s.get('active',True)]
    result=dict(credits=2,found=0,checked=0,items=[],sports=[s['key'] for s in sports if sport_game(s)])
    result.update(pm=len(entries),duel=0,expired=0,unknown=0,leagues=[],examples=[],catalog=[s['key'] for s in sports])
    counts={}
    for row in entries.values():
        code=row['slug'].split('-')[0]
        counts[code]=counts.get(code,0)+1
    selected=[]
    for code in sorted(counts,key=counts.get,reverse=True):
        candidates=[s for s in sports if sport_game(s)==code] or [s for s in sports if sport_game(s)=='*']
        if len(candidates)==1 and candidates[0] not in selected: selected.append(candidates[0])
    if not selected:
        result['note']='В каталоге DuelAPI не удалось определить дисциплину. Коэффициенты не запрашивались.'
        return result
    pairs=[]
    same=0
    latest=0
    now=time.time()
    for sport in selected[:None if direct else 3]:
        key=sport['key']
        if not re.fullmatch('[a-zA-Z0-9_-]+',key): raise ValueError('Неизвестный код спорта.')
        events=read('sports/'+key+'/events'+('?live='+mode if mode else ''))
        result['credits']+=5
        result['duel']+=len(events)
        result['leagues'].append(f'{key} ({len(events)})')
        for e in events:
            try:
                start=timestamp(e['commence_time'])
            except (TypeError,KeyError,AttributeError,ValueError):
                result['unknown']+=1
                continue
            latest=max(latest,start)
            if start < now-(8*3600 if e.get('live') else 0):
                result['expired']+=1
                continue
            if not e.get('home_team') or not e.get('away_team'): continue
            if len(result['examples'])<5:
                result['examples'].append(e['home_team']+' — '+e['away_team'])
            names={team(e['home_team']),team(e['away_team'])}
            if any(set(map(team,r['teams']))==names for r in entries.values()): same+=1
            ids=[k for k,r in entries.items() if matches(r,e,sport_game(sport))]
            if len(ids)==1 and re.fullmatch('[a-zA-Z0-9_-]+',str(e['id'])): pairs.append((ids[0],e))
    if latest:
        result['latest']=datetime.fromtimestamp(latest,timezone.utc).strftime('%d.%m.%Y %H:%M UTC')
    if not pairs:
        if not result['duel']: result['note']='DuelAPI вернул пустое расписание.'
        elif result['expired']==result['duel']:
            result['note']='Всё расписание DuelAPI устарело. Последний старт '+result['latest']+'. Коэффициенты не запрашивались.'
        elif result['unknown']==result['duel']:
            result['note']='Не удалось прочитать время матчей DuelAPI.'
        elif not same: result['note']='Пары команд не совпали. Сравните названия в деталях.'
        else: result['note']='Команды совпали, но отличаются стадия, дисциплина или время начала (допуск 15 минут), либо матч неоднозначен.'
    pairs=[p for p in pairs if sum(k==p[0] for k,_ in pairs)==1]
    if not pairs and not result.get("note"): result["note"]="Найдены дубли, автоматическое сравнение пропущено."
    pairs.sort(key=lambda p:(not entries[p[0]]['live'],entries[p[0]]['start']))
    result.update(found=len(pairs),checked=min(30 if direct else (37-result["credits"])//10,len(pairs)))
    result['credits']+=10*result['checked']
    def check(pair):
        k,e=pair
        row=entries[k]
        item=dict(id=k,duelPath=e.get('duelPath'),title=row['title'],start=row['start'],slug=row['slug'],live=row['live'],teams=row['teams'])
        try:
            detail=read('events/'+str(e['id']))
            quote=prices(row,e,detail)
            if not quote:
                books=[b for b in detail.get('bookmakers',[]) if b.get('key')=='duel']
                labels=[str(m.get('title') or m.get('key')) for b in books for m in b.get('markets',[])]
                reason='Нет однозначной открытой линии на победителя серии.'
                if not books: reason='В ответе DuelAPI нет раздела с коэффициентами Duel.'
                elif not any(b.get('last_update') for b in books): reason='Duel не указал время котировки.'
                elif detail.get('live') is not row['live']: reason='Стадия матча изменилась или неизвестна.'
                if labels: reason+=' Рынки Duel: '+', '.join(labels[:6])
                return dict(item,error=reason)
            odds,stamp=quote
            item.update(odds=odds,stamp=stamp,teams=row['teams'],live=row['live'])
            try:
                values=compare(row,odds,budget)
            except Exception:
                return dict(item,error='Стакан устарел или недоступен. Расчёт пропущен.')
            now=time.time()
            if not -3<=now-stamp<=(20 if row['live'] else 120) or (not row['live'] and now>=row['start']):
                return dict(item,error=f'Проверьте начало матча и время цены Duel. Возраст котировки {int(now-stamp)} сек. Расчёт пропущен.')
            return dict(item,odds=odds,values=values,stamp=stamp,teams=row['teams'],live=row['live'])
        except ValueError as exc:
            if str(exc).startswith(('DuelAPI','Стакан')): return dict(item,error=str(exc))
            return dict(item,error='Не удалось разобрать время или цену.')
        except Exception:
            return dict(item,error='Не удалось проверить коэффициенты или стакан.')
    with ThreadPoolExecutor(3) as pool:
        result['items']=list(pool.map(check,pairs[:result["checked"]]))
    return result

duel=SimpleNamespace(scan=scan)

BASE='https://api-a-c7818b61-600.sptpub.com/api/v4/{}/brand/2482975601191952386/en/'

SPORTS={'109':'cs2','110':'lol','111':'dota2','194':'val','128':'rl','118':'codmw'}

def convert(eid,event,live,stamp):
    desc=event.get('desc') or {}
    code=SPORTS.get(str(desc.get('sport')))
    players=desc.get('competitors') or []
    if not code or len(players)!=2 or desc.get('type')!='match' or desc.get('virtual'): return
    if (event.get('state') or {}).get('status')!=int(live): return
    names=[p['name'] for p in players]
    def iso(t): return datetime.fromtimestamp(t,timezone.utc).isoformat()
    result=dict(id=eid,live=live,home_team=names[0],away_team=names[1],
                commence_time=iso(desc['scheduled']),sport_key=code,bookmakers=[])
    # 186 is the series winner. 330 is a single map and must never be used.
    sides=((event.get('markets') or {}).get('186') or {}).get('') or {}
    if set(sides)!={'4','5'}: return result
    outcomes=[]
    for name,key in zip(names,('4','5')):
        side=sides[key]
        if not isinstance(side,dict) or set(side)!={'k'}: return result
        outcomes.append(dict(name=name,price=float(side['k'])))
    result['bookmakers']=[dict(key='duel',last_update=iso(stamp),markets=[dict(title='Winner',outcomes=outcomes)])]
    return result

def match_path(eid,desc,catalog):
    parts=[catalog[group].get(str(desc.get(field)),{}).get('slug','')
           for field,group in [('sport','sports'),('category','categories'),('tournament','tournaments')]]
    parts.append(desc.get('slug',''))
    if str(eid).isdigit() and all(re.fullmatch(r'[a-zA-Z0-9_-]+',v or '') for v in parts):
        return '/'+ '/'.join(parts)+'-'+str(eid)

def convert_all(events,catalog,live,stamp):
    result=[]
    for eid,event in events.items():
        try:
            row=convert(eid,event,live,stamp)
            if row:
                row['duelPath']=match_path(eid,event['desc'],catalog)
                result.append(row)
        except (ValueError,TypeError,KeyError,AttributeError): continue
    return result

def evaluate(rows,events,compare,budget,mode,game,warnings):
    def read(path):
        if path=='sports': return [dict(key=k) for k in SPORTS.values()]
        if path.startswith('events/'): return events[path.split('/')[1]]
        return [v for v in events.values() if v['sport_key']==path.split('/')[1]]
    result=duel.scan(rows,read,compare,budget,mode,game,direct=True)
    result['credits']=0
    result['source']='Duel.com'
    result['note']=(' '.join(warnings)+' '+result.get('note','').replace('DuelAPI','Duel.com')).strip()
    return result

async def markets():
    with lock:
        now = time.time()
        if now-cache.get('time',0)<45:
            return cache['rows']
        start = datetime.fromtimestamp(now-8*3600,timezone.utc).strftime('%Y-%m-%dT%H:00:00Z')
        base = 'https://gamma-api.polymarket.com/events?tag_slug=esports&closed=false&limit=100&order=startTime&ascending=true&start_time_min='+start
        rows = {}
        for offset in range(0,1000,100):
            events = await get(base+f'&offset={offset}')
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

def price_books(row,books,odds,budget,threshold,limit,role):
    now = time.time()
    if any(not -3<=now-int(b['timestamp'])/1000<=20 for b in books):
        raise ValueError('Стакан устарел. Повторите запрос.')
    results=[]
    for i,b in enumerate(books):
        x=quote(b,odds[1-i],budget,row['rate'],threshold,limit,role)
        if x:
            x.update(feeRate=row['rate'],minimum=float(b['min_order_size']))
            for side in ('bids','asks'):
                levels=[(float(a['price']),float(a['size'])) for a in b[side] if float(a['size'])>0]
                # The modal can size beyond the first visible levels.
                x[side]=sorted(levels) if side=='asks' else sorted(levels,reverse=True)[:14]
        results.append(x)
    return results

def patch(target, delta):
    """Betby deltas are sparse. Null removes an outcome, line or event."""
    for k,v in delta.items():
        if v is None:
            target.pop(k,None)
        elif isinstance(v,dict) and isinstance(target.get(k),dict):
            patch(target[k],v)
        else:
            target[k]=v

def poly_event(cache,event,minimum):
    kind=event.get('event_type')
    token=event.get('asset_id')
    if kind=='book' and token in minimum:
        previous=cache.get(token,{})
        cache[token]=dict(event,min_order_size=minimum[token],
                          tick_size=event.get('tick_size') or previous.get('tick_size'))
    elif kind=='tick_size_change' and token in cache:
        cache[token]=dict(cache[token],tick_size=event['new_tick_size'])
    elif kind=='price_change':
        for c in event['price_changes']:
            token=c['asset_id']
            if token not in cache: continue
            b=cache[token]
            if int(event['timestamp'])<int(b['timestamp']): raise ValueError('out of order')
            side={'BUY':'bids','SELL':'asks'}[c['side']]
            levels=[a for a in b[side] if float(a['price'])!=float(c['price'])]
            if float(c['size'])>0: levels.append(dict(price=c['price'],size=c['size']))
            cache[token]=dict(b,timestamp=event['timestamp'],**{side:levels})

def signature(x,odds):
    return tuple(round(v,8) for v in (odds,x['shares'],x['avg'],x['worstAsk'],x['fee']))

def track(old,values,odds,stamp,verified,now,threshold):
    active={}
    for i,x in enumerate(values):
        if not x or x['profit']<=0 or x['roi']+1e-9<threshold: continue
        if x['role']=='maker':
            x['state']='maker'
            continue
        sig=signature(x,odds[1-i])
        born,first,prev=old.get(i,(now,now,sig))
        if prev!=sig: first=now
        active[i]=(born,first,sig)
        x.update(since=born,state='pending')
        if verified and stamp>=first:
            requested,other=verified
            if requested>=first and now-requested<10 and other[i] and signature(other[i],odds[1-i])==sig:
                x['state']='confirmed'
                x['verifiedUntil']=requested+10
    return active

feeds={}
stream={}
http={}
busy=set()
watch={}
states={}
tasks=set()

def launch(coro):
    task=asyncio.create_task(coro)
    tasks.add(task)
    task.add_done_callback(tasks.discard)

async def follow(live):
    base=BASE.format('live' if live else 'prematch')
    while True:
        try:
            index=await get(base+'0')
            versions=index['top_events_versions']+index['rest_events_versions']
            if not 0<len(versions)<=32: raise ValueError()
            events={}
            catalog={k:{} for k in ('sports','categories','tournaments')}
            for page in await asyncio.gather(*(get(base+str(v)) for v in versions)):
                if index['epoch']!=page['epoch']: raise ValueError()
                for k in catalog: catalog[k].update(page.get(k,{}))
                events.update(page.get('events',{}))
            if not page['snapshot_complete']: raise ValueError()
            end=time.time()+300
            while time.time()<end:
                stamp=min(page['generated']/1000,page['version']/2000)
                lag=time.time()-stamp
                if -2<=lag<(5 if live else 12):
                    feeds[live]=stamp,{r['id']:r for r in convert_all(events,catalog,live,stamp)}
                t=time.time()
                d=await get(base+str(page['version']))
                if d['epoch']!=page['epoch'] or d['version']<=page['version'] or 'snapshot_complete' in d: break
                for k in catalog: patch(catalog[k],d.get(k,{}))
                patch(events,d.get('events',{}))
                page=d
                await asyncio.sleep(max(0,(.25 if lag>5 else .9)-(time.time()-t)))
        except Exception as exc:
            print('Duel',live,str(exc)[:100])
        await asyncio.sleep(3)

async def socket():
    while True:
        if not watch:
            await asyncio.sleep(.5)
            continue
        tokens=watch.copy()
        ws=WebSocket.new('wss://ws-subscriptions-clob.polymarket.com/ws/market')
        last=time.time()
        def message(event):
            nonlocal last
            last=time.time()
            if event.data=='PONG': return
            try:
                packet=json.loads(event.data)
                for item in packet if isinstance(packet,list) else [packet]:
                    poly_event(stream,item,tokens)
            except Exception:
                stream.clear()
                ws.close()
        handle=create_proxy(message)
        ws.onmessage=handle
        try:
            for i in range(60):
                if ws.readyState!=0: break
                await asyncio.sleep(.1)
            ws.send(json.dumps(dict(type='market',assets_ids=list(tokens))))
            ping=time.time()
            while ws.readyState==1 and tokens==watch and time.time()-last<20:
                if time.time()-ping>8:
                    ws.send('PING')
                    ping=time.time()
                await asyncio.sleep(.5)
        except Exception: pass
        finally:
            ws.onmessage=None
            ws.close()
            handle.destroy()
            stream.clear()
        await asyncio.sleep(2)

async def refresh(tokens):
    busy.add(tokens)
    start=time.time()
    try:
        pair=await asyncio.gather(*(get('https://clob.polymarket.com/book?token_id='+t) for t in tokens))
        if tuple(b['asset_id'] for b in pair)!=tokens: raise ValueError()
        http[tokens]=start,pair
    except Exception: http[tokens]=start,None
    finally: busy.discard(tokens)

def stamp(pair):
    return min(int(b['timestamp']) for b in pair)/1000 if pair and all(pair) else 0

async def run(request):
    q=json.loads(request)
    try: rows=await markets()
    except Exception as e:
        print(str(e)[:150])
        return json.dumps(dict(error='Расписание Polymarket недоступно.'))
    # On a cold start the first complete Duel snapshot may lag the schedule.
    for _ in range(60):
        if any(time.time()-t<(5 if phase else 12) and rows_for_phase
               for phase,(t,rows_for_phase) in feeds.items()): break
        await asyncio.sleep(.2)
    events={}
    warnings=[]
    for phase in (False,True):
        t,part=feeds.get(phase,(0,{}))
        if time.time()-t<(5 if phase else 12): events.update(part)
        else: warnings.append(('Лайв' if phase else 'Прематч')+' Duel ожидает данные.')
    if not events:
        states.clear()
        return json.dumps(dict(error='Duel не вернул свежую линию. Повторяем подключение…'))
    budget=float(q['budget'])
    threshold=float(q['threshold'] or 0)
    limit=float(q['limit']) if q['limit'] else None
    try: result=evaluate(rows,events,lambda *_:[],budget,'',q['game'],warnings)
    except ValueError as exc: return json.dumps(dict(error=str(exc)))
    now=time.time()
    targets={}
    active={}
    for m in result['items']:
        if m.get('error'): continue
        row=rows[m['id']]
        tokens=tuple(row['tokens'])
        targets.update({t:row['minimum'] for t in tokens})
        key=tokens,m['duelPath'],q['role'],budget,threshold,limit
        pair=[stream.get(t) for t in tokens]
        start,rest=http.get(tokens,(0,None))
        if stamp(pair)<stamp(rest): pair=rest
        m['transport']='HTTP' if pair is rest else 'WS'
        need=now-stamp(pair)>14
        def price(books):
            return price_books(row,books,m['odds'],budget,threshold,limit,q['role'])
        try:
            proof=None
            if rest and now-start<10:
                try: proof=(start,price(rest))
                except ValueError: pass
            if not stamp(pair): raise ValueError()
            m['values']=price(pair)
            state=track(states.get(key,{}),m['values'],m['odds'],m['stamp'],proof,now,threshold)
            if state: active[key]=state
        except Exception:
            m['error']='Ожидание свежего стакана'
        if (need or key in active) and tokens not in busy and now-start>(5 if key in active else 10):
            launch(refresh(tokens))
    states.clear()
    states.update(active)
    watch.clear()
    watch.update(targets)
    result.update(generated=now,ws=bool(stream))
    return json.dumps(result)

for live in (False,True): launch(follow(live))
launch(socket())
