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
