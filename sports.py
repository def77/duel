"""Full-game winners on the server. Keep trading slugs intact for exchange links."""
import json
import re
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import direct
import duel
import scanner

TAGS={'nba':'78','nhl':'79','soccer':'14','tennis':'85'}
LABELS={'nba':'NBA · с ОТ','nhl':'NHL · с ОТ и буллитами','soccer':'Футбол · 90 мин + добавленное',
        'tennis':'Теннис · проверьте правила снятия'}
MARKETS={'2':('nba','219'),'4':('nhl','406'),'1':('soccer','1'),'5':('tennis','186')}
TENNIS={'atp','wta','itf','utr','challenger','tennis','atpchallenger'}
LIMIT=48
NBA_TEAMS="""Atlanta Hawks|Boston Celtics|Brooklyn Nets|Charlotte Hornets|Chicago Bulls|
Cleveland Cavaliers|Dallas Mavericks|Denver Nuggets|Detroit Pistons|Golden State Warriors|
Houston Rockets|Indiana Pacers|Los Angeles Clippers|LA Clippers|Los Angeles Lakers|
Memphis Grizzlies|Miami Heat|Milwaukee Bucks|Minnesota Timberwolves|New Orleans Pelicans|
New York Knicks|Oklahoma City Thunder|Orlando Magic|Philadelphia 76ers|Phoenix Suns|
Portland Trail Blazers|Sacramento Kings|San Antonio Spurs|Toronto Raptors|Utah Jazz|
Washington Wizards|Trail Blazers""".replace('\n','').split('|')
NBA_NAMES={duel.norm(t):t.split()[-1] for t in NBA_TEAMS}


def name(team,game):
    if game=='tennis' and ', ' in team:
        team=' '.join(reversed(team.split(', ',1)))
    if game=='soccer':
        team=re.sub(r'^(?:FC|AFC|SC) | (?:AFC|FC|SC|Club)$','',team,flags=re.I)
    if game=='nba':
        team=NBA_NAMES.get(duel.norm(team),team)
    return duel.norm(team)


def widget(events,catalog,live,stamp):
    for eid,e in events.items():
        try:
            d=e['desc']
            sport=str(d['sport'])
            if sport not in MARKETS or d.get('virtual') or d['type']!='match' or e['state']['status']!=int(live):
                continue
            game,market=MARKETS[sport]
            league=catalog['tournaments'][str(d['tournament'])]['name']
            if game in ('nba','nhl') and league.lower()!=game:
                continue
            teams=[p['name'] for p in d['competitors']]
            if not isinstance(d.get('scheduled'),(float,int)) or not all(isinstance(t,str) and t.strip() for t in teams):continue
            if len(teams)!=2 or (game=='tennis' and ('doubles' in league.lower() or any('/' in t for t in teams))):
                continue
            keys=['1','3','2'] if game=='soccer' else ['4','5']
            sides=e['markets'][market]['']
            if set(sides)!=set(keys) or any(set(sides[k])!={'k'} for k in keys):
                continue
            odds=[float(sides[k]['k']) for k in keys]
            if not all(1<x<=1000 for x in odds): continue
            path=direct.match_path(eid,d,catalog)
            if path:
                yield dict(id=eid,sport_key=game,live=live,start=d['scheduled'],stamp=stamp,
                           teams=teams,odds=odds,duelPath=path)
        except (KeyError,ValueError,TypeError,AttributeError):
            continue


def fixture(game,slug,title):
    parts=slug.split('-')
    if not re.fullmatch(r'[a-z0-9]+-[a-z0-9]+-[a-z0-9]+-\d{4}-\d\d-\d\d',slug):return
    if game in ('nba','nhl') and parts[0]!=game:return
    if game=='tennis' and (parts[0] not in TENNIS or '/' in title or 'doubles' in title.lower()):return
    teams=re.split(r' vs\.? ',title.split(': ')[-1],flags=re.I)
    if len(teams)==2 and all(name(t,game) for t in teams) and name(teams[0],game)!=name(teams[1],game):return teams


def binary(game,teams,question,labels):
    if game!='soccer':
        if len(labels)==2 and set(labels)==set(teams):return labels,None
        return
    if labels!=['Yes','No']:return
    for side,team in enumerate(teams):
        if re.fullmatch(r'Will '+re.escape(team)+r' win on \d{4}-\d\d-\d\d\?',question):
            return ['Победа '+team,team+' не выиграет'],side
    if question in {f'Will {sep.join(teams)} end in a draw?' for sep in (' vs. ',' vs ')}:
        return ['Ничья','Без ничьей'],2


def poly_rows(game,events,now):
    rows={}
    for e in events:
        try:
            slug=e['slug']
            teams=fixture(game,slug,e['title'])
            if not teams or e.get('ended') or e.get('closed'):continue
            ts=datetime.fromisoformat(e['startTime'].replace('Z','+00:00')).timestamp()
            live=bool(e.get('live'))
            if not live and ts<=now:continue
            for m in e['markets']:
                if m.get('sportsMarketType')!='moneyline' or not m.get('acceptingOrders') or m.get('closed'):continue
                if game!='soccer' and m['question']!=e['title']:continue
                rules=m.get('description','').lower()
                if game=='soccer' and '90 minutes' not in rules:continue
                if game=='nba' and 'overtime' not in rules:continue
                if game=='nhl' and not ('overtime' in rules and 'shootout' in rules):continue
                result=binary(game,teams,m['question'],json.loads(m['outcomes']))
                tokens=json.loads(m['clobTokenIds'])
                fee=m.get('feeSchedule') or {}
                if not result or len(set(tokens))!=2 or len(tokens)!=2:continue
                if m.get('feesEnabled',True) and ('rate' not in fee or fee.get('exponent')!=1):continue
                sides,selection=result
                rows[str(m['id'])]=dict(game=game,fixture=teams,teams=sides,selection=selection,
                    slug=slug,title=e['title'],live=live,start=ts,tokens=tokens,
                    minimum=float(m.get('orderMinSize') or 5),rate=float(fee.get('rate',0)))
        except (KeyError,ValueError,TypeError,AttributeError):continue
    return rows


def poly_catalog():
    now=time.time()
    start=time.strftime('%Y-%m-%dT%H:00:00Z',time.gmtime(now-8*3600))
    def read(game):
        rows={}
        try:
            for offset in ([0,100] if game in ('soccer','tennis') else [0]):
                url=f'https://gamma-api.polymarket.com/events?tag_slug={game}&closed=false&limit=100&order=startTime&ascending=true&start_time_min={start}&offset={offset}'
                events=scanner.get(url)
                rows.update(poly_rows(game,events,now))
                if len(events)<100:break
            return rows,None
        except (OSError,ValueError,TypeError):
            return rows,game
    result={}
    failed=[]
    with ThreadPoolExecutor(2) as pool:
        for rows,err in pool.map(read,TAGS):
            result.update(rows)
            if err:failed.append(err)
    return result,failed


def predict_rows(categories,now):
    rows={}
    for c in categories:
        try:
            if c.get('status')!='OPEN' or not c.get('isVisible'):continue
            tags={str(t['id']) for t in c['tags']}
            games=[g for g,v in TAGS.items() if v in tags]
            if len(games)!=1:continue
            game=games[0]
            slug=c['slug']
            teams=fixture(game,slug,c['title'])
            dt=datetime.fromisoformat(c['startsAt'].replace('Z','+00:00'))
            if not teams or not dt.tzinfo or now-dt.timestamp()>8*3600:continue
            winners=[m for m in c['markets'] if m.get('marketType')=='SPORTS_MONEYLINE']
            if game!='soccer' and len(winners)!=1:continue
            for m in winners:
                if (m['tradingStatus']!='OPEN' or not m.get('isVisible') or m['status']!='REGISTERED'
                        or m.get('feeMultiplier') or m['makerFeeBps']!=0 or not 0<=m['feeRateBps']<=10000
                        or not 1<=m['decimalPrecision']<=8 or not str(m['id']).isdigit()):continue
                outcomes=sorted(m['outcomes'],key=lambda o:o['indexSet'])
                if [o['indexSet'] for o in outcomes]!=[1,2]:continue
                labels=[o['name'] for o in outcomes]
                if game!='soccer':
                    if m['question']!=c['title']:continue
                    codes=slug.split('-')[1:3]
                    if len(set(codes))==2 and set(o.lower() for o in labels)==set(codes):
                        labels=[teams[codes.index(o.lower())] for o in labels]
                result=binary(game,teams,m['question'],labels)
                if not result:continue
                sides,selection=result
                k=str(m['id'])
                rows[k]=dict(game=game,fixture=teams,teams=sides,selection=selection,
                    slug=slug,title=c['title'],live=dt.timestamp()<=now,start=dt.timestamp(),
                    predict=k,official=True,tick=10**-m['decimalPrecision'],rate=m['feeRateBps']/10000)
        except (KeyError,ValueError,TypeError,AttributeError):continue
    return rows


def match(rows,events,game,mode,now):
    index={}
    counts={}
    for e in events.values():
        g=e['sport_key']
        if g not in TAGS or game not in ('all',g) or (mode and e['live']!=int(mode)):continue
        if not e['live'] and e['start']<=now:continue
        names=tuple(sorted(name(t,g) for t in e['teams']))
        if not names[0] or names[0]==names[1]:continue
        counts[g]=counts.get(g,0)+1
        index.setdefault((g,e['live'],names),[]).append(e)
    groups={g:[] for g in TAGS}
    total=0
    for k,r in rows.items():
        g=r.get('game')
        if not g or game not in ('all',g) or (mode and r['live']!=int(mode)):continue
        if not r['live'] and r['start']<=now:continue
        total+=1
        names=tuple(sorted(name(t,g) for t in r['fixture']))
        matches=[e for e in index.get((g,r['live'],names),[]) if abs(e['start']-r['start'])<=900]
        if len(matches)!=1:continue
        e=matches[0]
        order=[name(t,g) for t in e['teams']]
        if g=='soccer':
            sel=r['selection']
            j=2 if sel==2 else order.index(name(r['fixture'][sel],g))
            odds=[e['odds'][j],None]  # Only buy NO against the matching 1/X/2.
        else:
            odds=[e['odds'][order.index(name(t,g))] for t in r['teams']]
        groups[g].append(dict(id=k,game=g,market=LABELS[g],teams=r['teams'],odds=odds,
                 title=LABELS[g]+' · '+r['title'],slug=r['slug'],live=e['live'],start=r['start'],
                 duelPath=e['duelPath'],stamp=e['stamp']))
    for group in groups.values():
        group.sort(key=lambda m:(not m['live'],m['start'],m['id']))
    # Round robin so football's three contracts cannot crowd out every other sport.
    items=[group[i] for i in range(max(map(len,groups.values()))) for group in groups.values() if i<len(group)]
    return dict(pm=total,duel=sum(counts.values()),found=len(items),checked=min(len(items),LIMIT),
                items=items[:LIMIT],leagues=[f'{g} ({n})' for g,n in counts.items()])


def evaluate(rows,events,budget,mode,game,warnings):
    out=match(rows,events,game,mode,time.time())
    notes=list(warnings)
    if out['found']>LIMIT:notes.append(f'Проверяем первые {LIMIT} спортивных рынков. Выберите отдельный спорт для детализации.')
    if game in ('all','esports'):
        esports={k:r for k,r in rows.items() if not r.get('game')}
        if esports:
            base=direct.evaluate(esports,events,lambda *_:[],budget,mode,'all',[])
            if not out['found'] and base.get('note'):notes.append(base['note'])
            for k in ('pm','duel','found','checked','items','leagues'):out[k]=base[k]+out[k]
            if base.get('samples') and not out['found']:out['samples']=base['samples']
    if not out['found']:notes.append('Нет общих рынков по командам, времени и стадии.')
    out['note']=' '.join(notes)
    return out
