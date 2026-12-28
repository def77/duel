import unicodedata, json, re, time
from datetime import datetime, timezone
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.error import HTTPError, URLError
from concurrent.futures import ThreadPoolExecutor

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def client(key):
    if not re.fullmatch(r'[A-Za-z0-9._-]{8,256}',key):
        raise ValueError('Проверьте формат ключа DuelAPI.')
    def read(path):
        req=Request('https://api.duelapi.com/v4/'+path,headers={'X-API-Key':key,'User-Agent':'OddsScanner/1.0'})
        try:
            with build_opener(NoRedirect).open(req,timeout=8) as r:
                return json.load(r)
        except HTTPError as e:
            raise ValueError(f'DuelAPI HTTP {e.code}. Проверьте доступ и баланс кредитов.') from None
        except (URLError,TimeoutError,ValueError):
            raise ValueError('DuelAPI не ответил или вернул неверный формат.') from None
    return read

def norm(s):
    return ''.join(c for c in s.casefold() if c.isalnum())

def team(value):
    clean=''.join(c for c in unicodedata.normalize('NFKD',value.casefold()) if not unicodedata.combining(c))
    clean=re.sub(r'^team\s+|\s+(?:e-?sports?|gaming)$','',clean.strip())
    name=norm(clean) or norm(value)
    return {'natusvincere':'navi','natusvincerejunior':'navijunior','ninjasinpyjamas':'nip',
            'zerotenacity':'z10','fazeclan':'faze','g2esports':'g2'}.get(name,name)

games={'codmw':['callofduty','codmw','callofdutymodernwarfare'],'cs2' :['cs2','counterstrike','counterstrike2','csgo'],'dota2':['dota2'],
       'lol':['lol','leagueoflegends'],'val':['valorant','val'],'hok':['hok','honorofkings','kingofglory'],'mlbb':['mlbb','mobilelegends','mobilelegendsbangbang'],
       'r6':['rainbowsix','rainbowsixsiege'],'rl':['rl','rocketleague'],'sc2':['starcraft2','starcraftii','starcraft']}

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
        result['samples']=[('Биржа',[' — '.join(r['teams']) for r in list(entries.values())[:5]]),('Duel',result['examples'])]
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
