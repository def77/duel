"""Public match-winner snapshots from the Betby widget on duel.com/sports."""
import re
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import duel

BASE='https://api-a-c7818b61-600.sptpub.com/api/v4/{}/brand/2482975601191952386/en/'
SPORTS={'109':'cs2','110':'lol','111':'dota2','194':'val','128':'rl','118':'codmw','134':'hok','201':'mlbb'}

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

def snapshot(fetch,live):
    base=BASE.format('live' if live else 'prematch')
    def part(version): return fetch(base+str(int(version)))
    index=part(0)
    versions=index['top_events_versions']+index['rest_events_versions']
    if not 0<len(versions)<=32: raise ValueError('Duel.com изменил формат расписания.')
    events={}
    catalog={key:{} for key in ("sports","categories","tournaments")}
    with ThreadPoolExecutor(4) as pool:
        for page in pool.map(part,versions):
            if page['epoch']!=index['epoch']: raise ValueError('Duel.com обновляет расписание.')
            for key in catalog: catalog[key].update(page.get(key,{}))
            events.update(page.get('events',{}))
    if not page['snapshot_complete']: raise ValueError('Duel.com вернул неполное расписание.')
    return events,catalog,page

def feed(fetch,live):
    events,catalog,page=snapshot(fetch,live)
    index=page
    base=BASE.format('live' if live else 'prematch')
    def part(version): return fetch(base+str(int(version)))
    # Follow the feed cursor. Discard changed lines rather than merging partial prices.
    stamp=page['generated']/1000
    for _ in range(10):
        if time.time()-stamp<=(5 if live else 12): break
        delta=part(page['version'])
        if delta['epoch']!=index['epoch'] or delta['version']==page['version'] or 'snapshot_complete' in delta: break
        for eid,change in delta.get('events',{}).items():
            if not change or set(change)-{'markets','score'} or '186' in (change.get('markets') or {}):
                events.pop(eid,None)
        page=delta
        stamp=min(page['generated']/1000,page['version']/2000)
    if not -3<=time.time()-stamp<=(18 if live else 90):
        raise ValueError('Duel.com вернул устаревшие данные.')
    return convert_all(events,catalog,live,stamp)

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

def scan(rows,fetch,compare,budget,mode,game):
    if mode not in ('','0','1') or game not in ('all',*SPORTS.values()): raise ValueError('Выберите доступную игру.')
    events={}
    warnings=[]
    with ThreadPoolExecutor(2) as pool:
        jobs={live:pool.submit(feed,fetch,live) for live in (False,True) if not mode or int(mode)==live}
        for live,job in jobs.items():
            try:
                for e in job.result(): events[e['id']]=e
            except Exception:
                warnings.append(('Лайв' if live else 'Прематч')+' Duel.com недоступен или устарел.')
    if len(warnings)==len(jobs): raise ValueError('Duel.com не вернул свежие данные. Повторите поиск.')
    return evaluate(rows,events,compare,budget,mode,game,warnings)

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
