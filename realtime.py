"""One shared pair of Duel cursors and one order book stream per venue."""
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import freshness
import direct
import predict
import predict_api
import scanner
import sports

URLS = {'poly':'wss://ws-subscriptions-clob.polymarket.com/ws/market',
        'predict':'wss://ws.predict.fun/ws'}
DUEL_TTL = {True:5, False:12}
feeds = {}
duel_rtt = {}
engines = {}
lock = threading.Lock()
checks = ThreadPoolExecutor(4)
# Keep at most one book request ahead of the schedule on the Playwright thread.
predict_checks = ThreadPoolExecutor(1)


def launch(fn, *args):
    threading.Thread(target=fn,args=args,daemon=True).start()


def patch(target, delta):
    """Betby deltas are sparse. Null removes an outcome, line or event."""
    for k,v in delta.items():
        if v is None:
            target.pop(k,None)
        elif isinstance(v,dict) and isinstance(target.get(k),dict):
            patch(target[k],v)
        else:
            target[k]=v


def follow(live):
    base=direct.BASE.format('live' if live else 'prematch')
    retry=1
    while True:
        try:
            events,catalog,page=direct.snapshot(scanner.get,live)
            restart=time.monotonic()+300
            while time.monotonic()<restart:
                stamp=min(page['generated']/1000,page['version']/2000)
                lag=time.time()-stamp
                if -2<=lag<DUEL_TTL[live]:
                    rows=direct.convert_all(events,catalog,live,stamp)
                    rows.extend(sports.widget(events,catalog,live,stamp))
                    feeds[live]=(stamp,{r['id']:r for r in rows})
                    retry=1
                t=time.monotonic()
                delta=scanner.get(base+str(page['version']))
                duel_rtt[live]=(time.time(),round(1000*(time.monotonic()-t)))
                if delta['epoch']!=page['epoch'] or 'snapshot_complete' in delta or delta['version']<=page['version']:
                    raise ValueError('cursor reset')
                for group in catalog: patch(catalog[group],delta.get(group,{}))
                patch(events,delta.get('events',{}))
                page=delta
                time.sleep(max(0,(.2 if lag>5 else .9)-(time.monotonic()-t)))
        except Exception as exc:
            logging.warning('Duel %s reconnect: %s',live,type(exc).__name__)
            time.sleep(retry)
            retry=min(20,retry*2)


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


def subscribe(venue,rows,publish,changed):
    from websockets.sync.client import connect
    cache={}
    minimum={t:r['minimum'] for r in rows.values() for t in r.get('tokens',[])}
    req=(dict(type='market',assets_ids=list(minimum)) if venue=='poly' else
         dict(method='subscribe',requestId=1,params=['predictOrderbook/'+k for k in rows]))
    headers = None
    if venue=='predict' and any(r.get('official') for r in rows.values()):
        headers = {'x-api-key':predict_api.client.key}
    with connect(URLS[venue],additional_headers=headers,open_timeout=7,close_timeout=1,ping_interval=5,ping_timeout=5,
                 max_size=8000000) as ws:
        ws.send(json.dumps(req))
        ping=last=time.monotonic()
        while not changed():
            if time.monotonic()-last>35:
                raise TimeoutError('silent market feed')
            if venue=='poly' and time.monotonic()-ping>8:
                ws.send('PING')
                ping=time.monotonic()
            try: raw=ws.recv(timeout=1)
            except TimeoutError: continue
            last=time.monotonic()
            if raw=='PONG': continue
            packet=json.loads(raw)
            if venue=='poly':
                touched=set()
                for e in packet if isinstance(packet,list) else [packet]:
                    poly_event(cache,e,minimum)
                    touched.add(e.get('asset_id'))
                    touched.update(c['asset_id'] for c in e.get('price_changes',[]))
                for k,r in rows.items():
                    if touched.intersection(r['tokens']) and all(t in cache for t in r['tokens']):
                        publish(k,[cache[t] for t in r['tokens']])
            elif packet.get('topic')=='heartbeat':
                ws.send(json.dumps(dict(method='heartbeat',data=packet['data'])))
            elif packet.get('success') is False:
                raise ValueError('subscription rejected')
            elif packet.get('topic','').startswith('predictOrderbook/'):
                data=packet['data']
                k=str(data['marketId'])
                if k in rows: publish(k,predict.convert(rows[k],data))


def fetch_books(row):
    if 'predict' in row: return predict.books(row)
    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(scanner.book,row['tokens']))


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


class Engine:
    def __init__(self,venue):
        self.venue=venue
        self.schedule=(0,{})
        self.sport_schedule=(0,{},'загружаем спортивное расписание')
        self.catalog_error=''
        self.catalog_note=''
        self.targets={}
        self.stream={}
        self.http={}
        self.pending={}
        self.hot=set()
        self.rtt=None
        self.reconnects=0
        self.profiles={}
        self.results={}
        self.online=False
        self.wake=threading.Event()
        self.guard=threading.Lock()
        self.book_note=''
        if venue=='predict' and predict_api.client.key:
            launch(self.batch_books)
        for job in (self.catalog,self.sport_catalog,self.socket,self.run): launch(job)

    def catalog(self):
        while True:
            try:
                rows,self.catalog_note=predict.catalog() if self.venue=='predict' else (scanner.markets(),'')
                self.schedule=(time.time(),rows)
                self.catalog_error=''
                self.wake.set()
                time.sleep(30)
            except Exception as exc:
                self.catalog_error=str(exc) if isinstance(exc,predict.FeedError) else 'ошибка расписания ('+type(exc).__name__+')'
                logging.warning('%s schedule: %s',self.venue,self.catalog_error)
                self.wake.set()
                time.sleep(10)

    def sport_catalog(self):
        if self.venue=='predict' and not predict_api.client.key:
            self.sport_schedule=(0,{},'Для спорта нужен официальный API Predict.fun')
            return
        while True:
            try:
                if self.venue=='poly':
                    rows,failed=sports.poly_catalog()
                    note=('Нет расписания: '+', '.join(failed)) if failed else ''
                else:
                    entries=predict_api.client.categories(','.join(sports.TAGS.values()))
                    rows=sports.predict_rows(entries,time.time())
                    note=f'Спорт · рынков {len(rows)}'
                self.sport_schedule=(time.time(),rows,note)
            except Exception as exc:
                stamp,rows,_=self.sport_schedule
                self.sport_schedule=(stamp,rows,'Ошибка расписания спорта · '+type(exc).__name__)
            self.wake.set()
            time.sleep(45)

    def socket(self):
        retry=1
        while True:
            rows=self.targets
            if not rows:
                time.sleep(.25)
                continue
            def publish(k,books):
                self.stream[k]=books
                self.online=True
                self.wake.set()
            try:
                subscribe(self.venue,rows,publish,lambda: rows is not self.targets)
                retry=1
            except Exception as exc:
                self.reconnects=getattr(self,'reconnects',0)+1
                logging.warning('%s socket: %s',self.venue,type(exc).__name__)
                retry=1 if self.online else min(30,retry*2)
            finally:
                self.online=False
                self.stream={}
                self.wake.set()
            time.sleep(retry)

    def store_http(self,k,start,books):
        now=time.time()
        if books:
            self.rtt=(now,round((now-start)*1000))
        self.http[k]=(start,freshness.checked(books,self.http.get(k,(0,None)),start,now))

    def batch_books(self):
        while True:
            rows = {k:r for k,r in self.targets.items() if r.get('official')}
            if not rows:
                self.book_note=''
                time.sleep(.5)
                continue
            hot=getattr(self,'hot',set())
            keys=sorted(rows,key=lambda k:k not in hot)
            try:
                for i in range(0,len(keys),100):
                    ids = keys[i:i+100]
                    start = time.time()
                    data = predict_api.client.books(ids)
                    for k in ids:
                        if self.targets.get(k) != rows[k]:
                            continue
                        books = predict.convert(rows[k],data[k]) if k in data else None
                        self.store_http(k,start,books)
                    self.wake.set()
                self.book_note='' if data else 'API не вернул стаканы.'
            except Exception as exc:
                self.book_note=str(exc) if isinstance(exc,predict_api.APIError) else 'Ошибка стаканов API.'
            time.sleep(2 if hot else 3)

    def refresh(self,k,row,interval):
        if row.get('official'): return
        if row.get('wsOnly'): return
        job=self.pending.get(k)
        if job and (not job.done() or time.time()-self.http.get(k,(0,None))[0]<interval): return
        def read():
            start=time.time()
            try: books=fetch_books(row)
            except Exception: books=None
            if self.targets.get(k)==row:
                self.store_http(k,start,books)
            self.wake.set()
        pool=predict_checks if self.venue=='predict' else checks
        self.pending[k]=pool.submit(read)

    def run(self):
        states={}
        previous=None
        matches={}
        while True:
            self.wake.wait(.5)
            self.wake.clear()
            try:
                with self.guard: profiles=list(self.profiles)
                states={p:states.get(p,{}) for p in profiles}
                now=time.time()
                updated,rows=self.schedule
                sport_time,sport_rows,sport_note=self.sport_schedule
                if now-updated>90: rows={}
                if now-sport_time>90: sport_rows={}
                rows={**rows,**sport_rows}
                events={}
                warnings=[note for note in (self.catalog_note,self.book_note) if note]
                snapshot=feeds.copy()
                for live in (False,True):
                    stamp,part=snapshot.get(live,(0,{}))
                    if now-stamp<DUEL_TTL[live]:
                        events.update(part)
                    else: warnings.append(('Лайв' if live else 'Прематч')+' Duel ожидает свежую линию.')
                if not rows or not events:
                    if not rows:
                        reason=self.catalog_error or ('расписание устарело' if updated else 'загружаем расписание')
                    else:
                        reason='нет свежей линии Duel'
                    self.results={p:dict(error=reason) for p in profiles}
                    states={}
                    self.targets={}
                    self.hot=set()
                    continue
                targets={}
                hot=set()
                output={}
                # Match once per filter, independent of budget and execution mode.
                revision=(updated,sport_time,sport_note,tuple((k,v[0]) for k,v in snapshot.items()),tuple(warnings),int(now))
                if previous!=revision:
                    matches={}
                    previous=revision
                for profile in profiles:
                    budget,threshold,limit,role,game,mode=profile
                    if (game,mode) not in matches:
                        filtered={k:e for k,e in events.items() if not mode or int(mode)==e['live']}
                        try:
                            if game in ('all','esports',*sports.TAGS):
                                extra=[sport_note] if sport_note and game!='esports' else []
                                if game in ('all','esports') and now-updated>90:
                                    extra.append(self.catalog_error or 'Загрузка киберспорта')
                                matches[game,mode]=sports.evaluate(rows,filtered,budget,mode,game,warnings+extra)
                            else:
                                matches[game,mode]=direct.evaluate(rows,filtered,lambda *_:[],budget,mode,game,warnings)
                        except ValueError as exc:
                            matches[game,mode]=dict(error=str(exc))
                    base=matches[game,mode]
                    if 'error' in base:
                        output[profile]=base
                        states[profile]={}
                        continue
                    items=[]
                    active={}
                    for original in base['items']:
                        m=original.copy()
                        items.append(m)
                        if m.get('error'): continue
                        k=m['id']
                        row=targets[k]=rows[k]
                        key=(k,m['duelPath'],m['live'])
                        stream=self.stream.get(k)
                        requested,http=(0,None) if row.get('wsOnly') else self.http.get(k,(0,None))
                        books=freshness.select(stream,http,now)
                        raw_time=max(freshness.timestamp(stream),freshness.timestamp(http))
                        if not self.online or not books or now-raw_time>12:
                            self.refresh(k,row,2 if k in self.hot else 5)
                        if not books:
                            m['error']='Загрузка стакана'
                            continue
                        def price(pair):
                            return scanner.price_books(row,pair,m['odds'],budget,threshold,limit,role)
                        try:
                            values=price(books)
                        except ValueError:
                            m['error']='Стакан устарел'
                            continue
                        if books[0].get('sourceTime'):
                            m['rechecked']=any(values)
                            for x,b in zip(values,books):
                                if x: x['sourceTime']=b['sourceTime']
                        m['values']=values
                        m['transport']='WS' if books is stream else 'HTTP'
                        verified=None
                        if role=='taker' and http and now-requested<10:
                            try:
                                proof=books if m.get('rechecked') else http
                                verified=(requested,price(proof))
                            except ValueError: pass
                        record=track(states[profile].get(key,{}),values,m['odds'],m['stamp'],verified,now,threshold)
                        if record:
                            active[key]=record
                            hot.add(k)
                            self.refresh(k,row,2)
                    states[profile]=active
                    def latency(sample,ttl=20):
                        return sample[1] if sample and now-sample[0]<ttl else None
                    health=dict(rest=latency(self.rtt),reconnects=self.reconnects,
                                duel={name:latency(duel_rtt.get(live),DUEL_TTL[live])
                                      for live,name in [(False,'pre'),(True,'live')]},
                                rechecked=sum(bool(m.get('rechecked')) for m in items),
                                fresh=sum(any(m.get('values',[])) for m in items))
                    output[profile]=dict(base,health=health,items=items,generated=now,ws=self.online,
                                         sources={str(k):v[0] for k,v in snapshot.items()})
                self.hot=hot
                if self.targets!=targets:
                    self.targets=targets
                    self.http={k:v for k,v in self.http.items() if k in targets}
                    self.pending={k:v for k,v in self.pending.items() if k in targets or not v.done()}
                self.results=output
            except Exception:
                if not threading.main_thread().is_alive(): return
                logging.exception('pricing')
                self.results={}
                states={}
                time.sleep(1)
            time.sleep(.12)

    def request(self,profile):
        with self.guard:
            self.profiles.pop(profile,None)
            now=time.monotonic()
            self.profiles[profile]=now
            # Keep independent confirmation histories for active Telegram budgets.
            while self.profiles:
                oldest=next(iter(self.profiles))
                if len(self.profiles)<=24 and now-self.profiles[oldest]<90:
                    break
                self.profiles.pop(oldest)
        self.wake.set()

    def read(self,profile):
        self.request(profile)
        for _ in range(70):
            data=self.results.get(profile)
            if data and (data.get('error') or time.time()-data['generated']<3):
                if data.get('error') or not data['found'] or any(any(m.get('values',[])) for m in data['items']): return data
                if _>8 and self.online: return data
            time.sleep(.1)
        if data and time.time()-data.get('generated',0)<5: return data
        return dict(error='Ожидаем свежие данные площадок. Повторяем подключение.')


def combined(pair,profile):
    # Both engines continuously reprice the same profile. Never wait for a slow
    # exchange when the other already has a fresh snapshot.
    for engine in pair.values():
        engine.request(profile)
    for _ in range(20):
        now=time.time()
        snapshots={v:e.results.get(profile) for v,e in pair.items()}
        ready={v:d for v,d in snapshots.items() if d and not d.get('error') and now-d['generated']<3}
        if ready or all(d and d.get('error') for d in snapshots.values()):
            break
        time.sleep(.05)
    if not ready:
        return dict(error=' · '.join(name+' — '+((snapshots[v] or {}).get('error') or 'загрузка')
                                    for v,name in [('poly','Polymarket'),('predict','Predict.fun')]))
    result={k:sum(d[k] for d in ready.values()) for k in ('pm','found','checked')}
    result.update(items=[dict(m,venue=v) for v,d in ready.items() for m in d['items']],
                  generated=max(d['generated'] for d in ready.values()),
                  ws=all(d['ws'] for d in ready.values()),
                  leagues=list(dict.fromkeys(l for d in ready.values() for l in d['leagues'])),
                  venues={})
    notes=[]
    for v,name in [('poly','Polymarket'),('predict','Predict.fun')]:
        d=ready.get(v)
        if d:
            result['venues'][v]={k:d[k] for k in ('found','checked','pm','duel','ws')}
            if d.get('health'): result['venues'][v]['health']=d['health']
            if d.get('samples'): result['venues'][v]['samples']=d['samples']
            note=d.get('note')
        else:
            note=(snapshots[v] or {}).get('error') or 'обновляем расчёты'
        if note:
            notes.append(f'{name} · {note}')
    result['note']=' · '.join(notes)
    return result


def scan(venue,budget,threshold,limit,role,game,mode):
    if not 1<=budget<=1000000 or mode not in ('','0','1') or game not in ('all','esports',*sports.TAGS,*direct.SPORTS.values()):
        raise ValueError('Проверьте параметры сканера.')
    with lock:
        if not engines:
            for live in (False,True): launch(follow,live)
        selected={}
        for v in (URLS if venue=='both' else [venue]):
            if v not in engines: engines[v]=Engine(v)
            selected[v]=engines[v]
    profile=(budget,threshold,limit,role,game,mode)
    return combined(selected,profile) if venue=='both' else selected[venue].read(profile)


def start():
    # Keep both default profiles warm, even before the first browser connects.
    for venue in URLS:
        launch(scan,venue,100,0,None,'taker','all','')
