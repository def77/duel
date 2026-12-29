"""Seven-day read-only observation of Edgeflow's localhost scanner."""
import json
import math
import os
import sqlite3
import statistics
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request

WEEK=7*86400
CURRENT='lifetime.sqlite3'
PREMATCH='prematch.sqlite3'
BANK=500000  # All cash amounts are integer cents.
BUDGET=1000
ROI=.5
DELAY=2
WINDOW=12
ROOT=Path('/var/lib/edgeflow-paper')
MSK=timezone(timedelta(hours=3))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


http=build_opener(ProxyHandler({}),NoRedirect)


def scan():
    body=dict(venue='both',direct=True,stream=True,game='all',mode='',role='taker',
              budget=BUDGET,threshold=ROI)
    req=Request('http://127.0.0.1:3000/scan',json.dumps(body).encode(),
                {'Content-Type':'application/json','X-Scan':'1'})
    with http.open(req,timeout=4) as response:
        return json.load(response)


def fresh(m,now):
    return (m.get('odds') and -3<=now-m['stamp']<(5 if m['live'] else 12)
            and (m['live'] or m['start']>now))


def book_fresh(x,now):
    return -3<=now-x['bookTime']<(10 if x.get('sourceTime') else 20)


def confirmed(m,x,now):
    return (x and x.get('role')=='taker' and x.get('state')=='confirmed'
            and x['verifiedUntil']>now and book_fresh(x,now)
            and x['profit']>0 and x['roi']+1e-9>=ROI and fresh(m,now))


def cents_up(value):
    return math.ceil(value*100-1e-8)


def payout(shares):
    return math.floor(shares*100+1e-8)


def fill(m,i,x,quantity,limit):
    """Walk asks for the original size, with a price ceiling. No partial fills."""
    if quantity<x['minimum'] or quantity<=0:
        return None
    left=quantity
    cost=fee=0.
    for p,n in sorted(x['asks']):
        if p>limit:
            break
        if not (0<p<1 and n>0):
            continue
        take=min(n,left)
        cost+=p*take
        fee+=x['feeRate']*p*(1-p)*take
        left-=take
        if left<=1e-8:
            break
    if left>1e-8 or cost<1:
        return None
    net=quantity
    if m['venue']=='predict':
        # Taker buys on Predict pay fees in received shares.
        avg=cost/quantity
        fee=x['feeRate']*min(avg,1-avg)*quantity
        net-=fee/avg
        debit=cents_up(cost)
    else:
        debit=cents_up(cost+fee)
    return dict(exchange=debit,fee=round(fee,6),shares=net,avg=cost/quantity,
                hedge=cents_up(net/m['odds'][1-i]))


def eligible(q,odds):
    total=q['exchange']+q['hedge']
    profit=min(payout(q['shares']),math.floor(q['hedge']*odds+1e-8))-total
    return total<=BUDGET*100 and profit*100>=ROI*total


def initial(m,i,x,now):
    odds=m['odds'][1-i]
    # Leave room for cent rounding on both legs.
    size=math.floor(x['shares']*100)/100
    for _ in range(5):
        q=fill(m,i,x,size,x['worstAsk'])
        if not q or q['exchange']+q['hedge']<=BUDGET*100:
            break
        size=round(size-.01,2)
    result=dict(at=now,budget=BUDGET,title=m['title'],teams=m['teams'],venue=m['venue'],market=str(m['id']),
                game=m.get('game','esports'),slug=m['slug'],live=m['live'],start=m['start'],side=i,odds=odds,
                size=size,limit=x['worstAsk'],roi=x['roi'],stamp=m['stamp'],book=x['bookTime'],
                path=m.get('duelPath'),status='book')
    if not q or not eligible(q,odds):
        result['status']='rounding'
    else:
        result.update(q,planA=q["exchange"],planB=q["hedge"])
    return result


def protect_poly(t,m,x,now,free):
    """Sweep a fresh Polymarket book once, only after simulated Duel acceptance."""
    # The first order already reserved exchange cents. Other pending positions
    # retain their own reservations, even across a restart.
    budget=min(t['budget']*100-t['hedge'],t['exchange']+max(0,free))
    if budget<=0 or not 0<=x['feeRate']<1:
        return
    left=t['size']
    cost=quantity=0.
    for p,n in sorted(x['asks']):
        if not (0<p<1 and 0<n<math.inf):
            continue
        unit=p+x['feeRate']*p*(1-p)
        take=min(left,n,max(0,budget/100-cost)/unit)
        quantity+=take
        cost+=unit*take
        left-=take
        if left<=1e-8 or take<n:
            break
    units=min(payout(quantity),payout(t['size']))
    q=fill(m,t['side'],x,units/100,1)
    if not q or q['exchange']>budget:
        return
    q['hedge']=t['hedge']
    total=q['exchange']+t['hedge']
    worst=min(payout(q['shares']),math.floor(t['hedge']*t['finalOdds']+1e-8))-total
    if worst<=-t['hedge']:
        return
    t.update(q,bought=now,protection=True,worst=worst)
    if units==payout(t['size']):
        t.update(status='both',profit=worst,release=max(now,t['start'])+4*3600)
    else:
        # Keep both debits locked and report the residual downside separately.
        t.update(status='exposed',reason='partial')


def reverse(t,m,now,ending,free=0):
    """Same two timed phases as advance(), but the first debit belongs to Duel."""
    first=t['status']=='book'
    start=t['at'] if first else t['accepted']
    if ending or now-start>WINDOW:
        t.update(status='timeout' if first else 'exposed',reason='end' if ending else 'timeout',checked=now)
        return
    if now-start<DELAY or not m or m['slug']!=t['slug'] or m['teams']!=t['teams'] or m['live']!=t['live'] or m.get('duelPath')!=t['path']:
        return
    i=t['side']
    x=(m.get('values') or [None,None])[i]
    if first:
        if not fresh(m,now) or m['stamp']<=t['stamp'] or m['stamp']<t['at']:
            return
        odds=m['odds'][1-i]
        if odds<t['odds']:
            t.update(status='price',reason='odds',checked=now,nextOdds=odds)
            return
        # Do not place the first leg if the latest visible book already fails.
        if not x or not book_fresh(x,now) or x['bookTime']<t['book']:
            return
        q=fill(m,i,x,t['size'],t['limit'])
        if not q:
            t.update(status='depth',checked=now)
        elif not eligible(q,odds) or q['exchange']+q['hedge']>t['exchange']+t['hedge']:
            t.update(status='price',checked=now)
        else:
            t.update(status='duel',accepted=now,finalStamp=m['stamp'],finalOdds=odds,
                     firstBook=x['bookTime'],hedge=q['hedge'],exchange=t['planA']+t['planB']-q['hedge'])
        return
    # After Duel has accepted, changing Duel odds cannot change the contracted payout.
    if not x or not book_fresh(x,now) or x['bookTime']<t['firstBook']:
        return
    if (x['bookTime']<=t['firstBook'] or x['bookTime']<start) and x.get('verifiedUntil',0)-10<start:
        return
    t.update(checked=now,nextBook=x['bookTime'])
    fixed=dict(m,odds=[t['finalOdds']]*2)
    q=fill(fixed,i,x,t['size'],t['limit'])
    if t.get('protectPoly') and t['venue']=='poly' and (
            not q or q['exchange']>t['exchange'] or not eligible(dict(q,hedge=t['hedge']),t['finalOdds'])):
        protect_poly(t,fixed,x,now,free)
        return
    if not q:
        t.update(status='exposed',reason='depth')
        return
    q['hedge']=t['hedge']
    total=q['exchange']+q['hedge']
    if total>t['exchange']+t['hedge'] or not eligible(q,t['finalOdds']):
        t.update(status='exposed',reason='price')
        return
    profit=min(payout(q['shares']),math.floor(t['hedge']*t['finalOdds']+1e-8))-total
    t.update(q,status='both',bought=now,profit=profit,release=max(now,t['start'])+4*3600)


def exposure(t):
    if t.get('reason')=='partial':
        return max(0,-t['worst'])
    return t['hedge'] if t.get('order')=='duel' else t['exchange']


def metrics(rows,now):
    rows=list(rows)
    pairs=[t for t in rows if t['status']=='both']
    exposed=[t for t in rows if t['status'] in ('duel','exposed')]
    pending=sum(t['status'] in ('book','duel') for t in rows)
    slips=[100*(t['avg']-t['signalAvg']) for t in pairs if 'signalAvg' in t]
    closed=len(rows)-pending
    return dict(protected=sum(bool(t.get('protection')) for t in pairs),
                partialHedges=sum(t.get('reason')=='partial' for t in exposed),
                protectionPnl=sum(t['profit'] for t in pairs if t.get('protection')),
                count=len(rows),pending=pending,pairs=len(pairs),exposed=sum(exposure(t)>0 for t in exposed),
                funds=sum(t['status']=='funds' for t in rows),
                rate=100*len(pairs)/closed if closed else None,
                slip=sum(slips)/len(slips) if slips else None,
                profit=sum(t['profit'] for t in pairs),risk=sum(map(exposure,exposed)),
                free=available(rows,now))


def compare_report(run):
    meta=run.info
    now=meta['last']
    state='завершён' if now>=meta['end'] else 'идёт'
    title='Только прематч' if run.prematch else 'Парный тест'
    lines=[f'{title} · {state} · МСК',f"{clock(meta['start'])} → {clock(meta['end'])}",
           f'Срез {clock(now)} · два банка по $5 000',
           f'Тейкер ≥ {ROI}% · до ${BUDGET} на пару · задержки от {DELAY} с']
    for order,label in [('exchange','Биржа → Duel'),('duel','Duel → Биржа')]:
        v=metrics((t for t in run.trades.values() if t['order']==order),now)
        slip='—' if v['slip'] is None else f"{v['slip']:+.3f} ¢"
        rate='—' if v['rate'] is None else f"{v['rate']:.1f}%"
        lines.extend(['',label,f"Сигналов {v['count']} · в проверке {v['pending']} · нет средств {v['funds']}",
                      f"Пар {v['pairs']} · {rate} завершённых попыток",
                      f"Расчёт пар ${v['profit']/100:+,.2f} · свободно ${v['free']/100:,.2f}",
                      f"Защитных выкупов {v['protected']} · итог ${v['protectionPnl']/100:+,.2f} · частичных {v['partialHedges']}",
                      f"С открытым риском {v['exposed']} · риск ${v['risk']/100:,.2f}",
                      f"Если все непокрытые проиграют · ${(v['profit']-v['risk'])/100:+,.2f}",
                      f"Среднее изменение цены покупки · {slip}"])
    if run.measure:
        life=life_summary(run.db)
        median='—' if life['median'] is None else f"{life['median']:.1f} с"
        lines.extend(['','Жизнь вилок от первого подтверждения',
                      f"Активны {life['active']} · завершены {life['closed']} · прерваны {life['interrupted']}",
                      f"Медиана завершённых {median} · от 10 с {life['ten']} из {life['closed']}"])
    outcomes={}
    for key,t in run.trades.items():
        outcomes.setdefault(key.split(':',1)[1],{})[t['order']]=t['status']
    finished=[r for r in outcomes.values() if len(r)==2 and not {'book','duel','funds'}.intersection(r.values())]
    a=sum(r['exchange']=='both' and r['duel']!='both' for r in finished)
    b=sum(r['duel']=='both' and r['exchange']!='both' for r in finished)
    common=sum(r['duel']==r['exchange']=='both' for r in finished)
    lines+=['',f'Завершены в обеих моделях при наличии денег · {len(finished)}',
            f'Успех в обеих · {common} · только биржа первой · {a} · только Duel первым · {b}',
            f"Обе ленты ~{100*meta['coverage']/max(1,now-meta['start']):.1f}% времени",
            'Виртуальная модель. Приём Duel и персональные лимиты неизвестны.']
    return '\n'.join(lines)


def advance(t,m,now,ending=False,free=0):
    if t.get('order')=='duel':
        return reverse(t,m,now,ending,free)
    first=t['status']=='book'
    start=t['at'] if first else t['bought']
    if ending or now-start>WINDOW:
        t.update(status='timeout' if first else 'exposed',reason='end' if ending else 'timeout',checked=now)
        return
    if now-start<DELAY:
        return
    if (not m or m['slug']!=t['slug'] or m['teams']!=t['teams'] or m['live']!=t['live']
            or m.get('duelPath')!=t['path'] or not fresh(m,now)):
        return
    i=t['side']
    odds=m['odds'][1-i]
    if first:
        x=(m.get('values') or [None,None])[i]
        if not x or not book_fresh(x,now) or x['bookTime']<t['book']:
            return
        # A new book event or a subsequent independent HTTP check is required.
        if (x['bookTime']<=t['book'] or x['bookTime']<t['at']) and x.get('verifiedUntil',0)-10<t['at']:
            return
        t.update(checked=now,nextBook=x['bookTime'],nextOdds=odds)
        q=fill(m,i,x,t['size'],t['limit'])
        if not q:
            t['status']='depth'
        elif odds<t['odds'] or not eligible(q,odds):
            t['status']='price'
        elif q['exchange']+q['hedge']>t['exchange']+t['hedge']:
            t['status']='price'
        else:
            t.update(q,status='duel',bought=now,firstStamp=m['stamp'],firstOdds=odds)
    elif m['stamp']>t['firstStamp'] and m['stamp']>=t['bought']:
        t.update(finalOdds=odds,checked=now,finalStamp=m['stamp'])
        if odds<t['firstOdds']:
            t.update(status='exposed',reason='odds')
        else:
            total=t['exchange']+t['hedge']
            profit=min(payout(t['shares']),math.floor(t['hedge']*odds+1e-8))-total
            t.update(status='both',profit=profit,release=max(now,t['start'])+4*3600)


def available(trades,now):
    cash=BANK
    for t in trades:
        if t['status']=='both' and now>=t['release']:
            cash+=t['profit']
        elif t['status'] in ('book','duel','both'):
            cash-=t['exchange']+t['hedge']
        elif t['status']=='exposed':
            cash-=t['exchange']+t['hedge'] if t.get('reason')=='partial' else exposure(t)
    return cash


def life_summary(db):
    durations=[]
    live=interrupted=0
    for status,seconds in db.execute('SELECT status, last-start FROM lifetimes'):
        if status=='closed':
            durations.append(seconds)
        elif status=='open':
            live+=1
        else:
            interrupted+=1
    return dict(active=live,interrupted=interrupted,closed=len(durations),
                median=statistics.median(durations) if durations else None,
                ten=sum(t>=10 for t in durations))


def observe(db,matches,now,ending):
    # The same event can cross the threshold repeatedly and on both exchanges.
    # Measure once per direction, regardless of bankroll and order of execution.
    active={tuple(json.loads(key)): (uid,last) for uid,key,last in
            db.execute("SELECT id,signal,last FROM lifetimes WHERE status='open'")}
    for key,(uid,last) in list(active.items()):
        venue,market,side,stage,event=key
        m=matches.get((venue,market))
        vals=(m.get('values') or []) if m else []
        x=vals[side] if len(vals)>side else None
        status='end' if ending else 'gap'
        if (not ending and 0<=now-last<=2.5 and x and m['live']==stage
                and (m.get('duelPath') or m['slug'])==event and fresh(m,now)
                and book_fresh(x,now)):
            if x['profit']>0 and x['roi']+1e-9>=ROI:
                db.execute('UPDATE lifetimes SET last=?,peak=max(peak,?) WHERE id=?',(now,x['roi'],uid))
                continue
            status='closed'
        db.execute('UPDATE lifetimes SET status=? WHERE id=?',(status,uid))
        del active[key]
    if ending:
        return
    for (venue,market),m in matches.items():
        for side,x in enumerate(m.get('values') or []):
            if not confirmed(m,x,now):
                continue
            key=(venue,market,side,m['live'],m.get('duelPath') or m['slug'])
            if key not in active:
                db.execute("""INSERT INTO lifetimes(signal,venue,stage,title,team,start,last,peak,status,game)
                              VALUES(?,?,?,?,?,?,?,?,'open',?)""",
                           (json.dumps(key),venue,m['live'],m['title'],m['teams'][side],now,now,x['roi'],m.get('game','esports')))


class Run:
    def __init__(self,path,now,paired=False,measure=False,prematch=False):
        self.prematch=prematch
        self.measure=measure
        self.paired=paired
        self.db=sqlite3.connect(path)
        with self.db:
            if measure:
                self.db.execute("""CREATE TABLE IF NOT EXISTS lifetimes(
                    id INTEGER PRIMARY KEY,signal TEXT,venue TEXT,stage INTEGER,title TEXT,
                    team TEXT,start REAL,last REAL,peak REAL,status TEXT)""")
                if not any(row[1]=='game' for row in self.db.execute('PRAGMA table_info(lifetimes)')):
                    self.db.execute("ALTER TABLE lifetimes ADD COLUMN game TEXT DEFAULT 'esports'")
                self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS active_signal ON lifetimes(signal) WHERE status='open'")
            self.db.execute('CREATE TABLE IF NOT EXISTS run(id INTEGER PRIMARY KEY, body TEXT)')
            self.db.execute('CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY, body TEXT)')
            self.db.execute('INSERT OR IGNORE INTO run VALUES(1,?)',
                (json.dumps(dict(start=now,end=now+WEEK,last=now,prematch=prematch,polls=0,errors=0,partial=0,coverage=0)),))
        self.info=json.loads(self.db.execute('SELECT body FROM run').fetchone()[0])
        if self.info.get('prematch',False)!=prematch:
            self.db.close()
            raise ValueError('Simulation mode mismatch')
        self.trades={k:json.loads(v) for k,v in self.db.execute('SELECT id,body FROM attempts')}
        self.saved=self.info['last']

    def tick(self,data,now):
        info=self.info
        ending=now>=info['end']
        now=min(now,info['end'])
        dirty=set()
        candidates=[]
        if not ending:
            info['polls']+=1
            if data.get('error') or not data.get('venues'):
                info['errors']+=1
            elif len(data['venues'])<2:
                info['partial']+=1
            else:
                info['coverage']+=max(0,min(2,now-info['last']))
        info['last']=now
        matches={(m['venue'],str(m['id'])):m for m in data.get('items',[])
                 if not self.prematch or (m.get('live') is False and (m.get('start') or 0)>now)}
        for key,t in self.trades.items():
            if t['status'] in ('book','duel'):
                status=t['status']
                free=0
                if self.prematch and now>=t['start']:
                    t.update(status='timeout' if status=='book' else 'exposed',reason='kickoff',checked=now)
                    dirty.add(key)
                    continue
                if status=='duel' and t.get('protectPoly'):
                    free=available((r for r in self.trades.values() if r.get('order')=='duel'),now)
                advance(t,matches.get((t['venue'],t['market'])),now,ending,free)
                if t['status']!=status:
                    dirty.add(key)
        if not ending:
            orders=('exchange','duel') if self.paired else ('exchange',)
            cash={o:available((t for t in self.trades.values() if t.get('order','exchange')==o),now)
                  for o in orders}
            for (venue,market),m in matches.items():
                for i,x in enumerate(m.get('values') or []):
                    if confirmed(m,x,now):
                        candidates.append((x['roi'],m,i,x))
            for _,m,i,x in sorted(candidates,key=lambda c:-c[0]):
                event=m.get('duelPath') or m['slug']
                for order in orders:
                    key=order+':'+event if self.paired else event
                    if key in self.trades:
                        continue
                    t=initial(m,i,x,now)
                    if self.measure and order=='duel' and venue=='poly':
                        t['protectPoly']=True
                    if self.paired:
                        t.update(order=order,signalAvg=x.get('avg',t.get('avg',x['worstAsk'])))
                    if t['status']=='book':
                        amount=t['exchange']+t['hedge']
                        if cash[order]<amount:
                            t['status']='funds'
                        else:
                            cash[order]-=amount
                    self.trades[key]=t
                    dirty.add(key)
        tracking=self.measure and not ending and (candidates or self.db.execute(
            "SELECT 1 FROM lifetimes WHERE status='open' LIMIT 1").fetchone())
        if tracking or dirty or ending or now-self.saved>=15:
            with self.db:
                if self.measure:
                    observe(self.db,matches,now,ending)
                self.db.executemany('INSERT OR REPLACE INTO attempts VALUES(?,?)',
                                    [(key,json.dumps(self.trades[key],ensure_ascii=False)) for key in dirty])
                self.db.execute('UPDATE run SET body=? WHERE id=1',(json.dumps(info),))
            self.saved=now
        return ending


def clock(t):
    return datetime.fromtimestamp(t,MSK).strftime('%d.%m %H:%M:%S')


def report(run):
    meta=run.info
    now=meta['last']
    all_rows=list(run.trades.values())
    def count(*states):
        return sum(t['status'] in states for t in all_rows)
    both=[t for t in all_rows if t['status']=='both']
    exposed=[t for t in all_rows if t['status']=='exposed']
    risk=sum(t['exchange'] for t in exposed)
    pnl=sum(t['profit'] for t in both)
    volume=sum(t['exchange']+t['hedge'] for t in both)
    pending=count('book','duel')
    checked=len(all_rows)-pending-count('funds')
    percent=f'{100*len(both)/checked:.1f}%' if checked else '—'
    state='завершён' if now>=meta['end'] else 'идёт'
    lines=[f'Симулятор · {state} · МСК',f"{clock(meta['start'])} → {clock(meta['end'])}",
           f'Срез {clock(now)} · тейкер ≥ {ROI}% · до ${BUDGET}',
           f'Виртуальный банк ${BANK/100:,.2f} · свободно ${available(all_rows,now)/100:,.2f}',
           '',f'Уникальных сигналов {len(all_rows)} · в проверке {pending}',
           f'Обе стороны прошли модель {len(both)} из {checked} ({percent})',
           f"Polymarket {sum(t['venue']=='poly' for t in both)} · Predict.fun {sum(t['venue']=='predict' for t in both)}",
           f"Недостаточно денег {count('funds')} · округление {count('rounding')}",
           f"Стакан {count('depth')} · цена {count('price')} · нет проверки {count('timeout')}",
           f"Только первая сторона {len(exposed)} · риск ${risk/100:,.2f}",
           '',f'Оборот пар ${volume/100:,.2f} · расчёт пар ${pnl/100:+,.2f}',
           f'Если все непокрытые проиграют · ${(pnl-risk)/100:+,.2f}',
           f"Обе ленты доступны ~{100*meta['coverage']/max(1,now-meta['start']):.1f}% времени",
           f"Опросов {meta['polls']} · ошибок {meta['errors']} · неполных {meta['partial']}",
           '','Сутки · сигналов / пар / расчёт пар']
    for d in range(7):
        a=meta['start']+d*86400
        if a>now:
            break
        day=[t for t in all_rows if a<=t['at']<a+86400]
        passed=[t for t in day if t['status']=='both']
        lines.append(f"{d+1} · {len(day)} / {len(passed)} / ${sum(t['profit'] for t in passed)/100:+.2f}")
    lines.append('Только модель. Лимиты и приём ставки Duel неизвестны. Разблокировка пар условная.')
    return '\n'.join(lines)


def publish(run,root):
    name='prematch' if run.prematch else 'report'
    temp=root/(name+'.tmp')
    temp.write_text((compare_report(run) if run.paired else report(run))+'\n')
    temp.chmod(0o644)
    temp.replace(root/(name+'.txt'))


def summary(prematch=False):
    try:
        path=ROOT/('prematch.txt' if prematch else 'report.txt')
        text=path.read_text()
        if time.time()-path.stat().st_mtime>60 and '· завершён ·' not in text:
            return '⚠ Нет свежего отчёта. Последний снимок\n'+text
        return text
    except OSError:
        return 'Отчёта пока нет. Проверь службу edgeflow-paper.'


def main():
    os.umask(0o077)
    now=time.time()
    runs=[Run(ROOT/CURRENT,now,paired=True,measure=True),
          Run(ROOT/PREMATCH,now,paired=True,measure=True,prematch=True)]
    runs.extend(Run(ROOT/file,now,paired=paired)
                for file,paired in [('week.sqlite3',False),('comparison.sqlite3',True)] if (ROOT/file).is_file())
    last=None
    while runs:
        started=time.monotonic()
        try:
            data=scan() if any(now<r.info['end'] for r in runs) else {}
        except (OSError,ValueError):
            data={}
        now=time.time()
        refresh=last is None or started-last>=10
        for run in runs.copy():
            done=run.info['last']>=run.info['end'] or run.tick(data,now)
            if run.measure and (done or refresh):
                publish(run,ROOT)
            if done:
                run.db.close()
                runs.remove(run)
        if refresh:
            last=started
        if runs:
            time.sleep(max(.1,1-(time.monotonic()-started)))


if __name__=='__main__':
    main()
