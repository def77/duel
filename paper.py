"""Seven-day read-only observation of Edgeflow's localhost scanner."""
import json
import math
import os
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request

WEEK=7*86400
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


def confirmed(m,x,now):
    return (x and x.get('role')=='taker' and x.get('state')=='confirmed'
            and x['verifiedUntil']>now and -3<=now-x['bookTime']<20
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
                slug=m['slug'],live=m['live'],start=m['start'],side=i,odds=odds,
                size=size,limit=x['worstAsk'],roi=x['roi'],stamp=m['stamp'],book=x['bookTime'],
                path=m.get('duelPath'),status='book')
    if not q or not eligible(q,odds):
        result['status']='rounding'
    else:
        result.update(q,planA=q["exchange"],planB=q["hedge"])
    return result


def advance(t,m,now,ending=False):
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
        if not x or now-x['bookTime']>20 or x['bookTime']<t['book']:
            return
        # A new book event or a subsequent independent HTTP check is required.
        if x['bookTime']<=t['book'] and x.get('verifiedUntil',0)-10<t['at']:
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
            cash-=t['exchange']
    return cash


class Run:
    def __init__(self,path,now):
        self.db=sqlite3.connect(path)
        with self.db:
            self.db.execute('CREATE TABLE IF NOT EXISTS run(id INTEGER PRIMARY KEY, body TEXT)')
            self.db.execute('CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY, body TEXT)')
            self.db.execute('INSERT OR IGNORE INTO run VALUES(1,?)',
                (json.dumps(dict(start=now,end=now+WEEK,last=now,polls=0,errors=0,partial=0,coverage=0)),))
        self.info=json.loads(self.db.execute('SELECT body FROM run').fetchone()[0])
        self.trades={k:json.loads(v) for k,v in self.db.execute('SELECT id,body FROM attempts')}
        self.saved=self.info['last']

    def tick(self,data,now):
        info=self.info
        ending=now>=info['end']
        now=min(now,info['end'])
        dirty=set()
        if not ending:
            info['polls']+=1
            if data.get('error') or not data.get('venues'):
                info['errors']+=1
            elif len(data['venues'])<2:
                info['partial']+=1
            else:
                info['coverage']+=max(0,min(2,now-info['last']))
        info['last']=now
        matches={(m['venue'],str(m['id'])):m for m in data.get('items',[])}
        for key,t in self.trades.items():
            if t['status'] in ('book','duel'):
                status=t['status']
                advance(t,matches.get((t['venue'],t['market'])),now,ending)
                if t['status']!=status:
                    dirty.add(key)
        if not ending:
            cash=available(self.trades.values(),now)
            candidates=[]
            for (venue,market),m in matches.items():
                for i,x in enumerate(m.get('values') or []):
                    if confirmed(m,x,now):
                        candidates.append((x['roi'],m,i,x))
            for _,m,i,x in sorted(candidates,key=lambda c:-c[0]):
                key=m.get('duelPath') or m['slug']
                if key in self.trades:
                    continue
                t=initial(m,i,x,now)
                if t['status']=='book':
                    amount=t['exchange']+t['hedge']
                    if cash<amount:
                        t['status']='funds'
                    else:
                        cash-=amount
                self.trades[key]=t
                dirty.add(key)
        if dirty or ending or now-self.saved>=15:
            with self.db:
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
    temp=root/'report.tmp'
    temp.write_text(report(run)+'\n')
    temp.chmod(0o644)
    temp.replace(root/'report.txt')


def summary():
    try:
        path=ROOT/'report.txt'
        text=path.read_text()
        if time.time()-path.stat().st_mtime>60 and '· завершён ·' not in text:
            return '⚠ Нет свежего отчёта. Последний снимок\n'+text
        return text
    except OSError:
        return 'Отчёта пока нет. Проверь службу edgeflow-paper.'


def main():
    os.umask(0o077)
    run=Run(ROOT/'week.sqlite3',time.time())
    last=0
    while True:
        started=time.monotonic()
        try:
            data=scan() if time.time()<run.info['end'] else {}
        except (OSError,ValueError):
            data={}
        done=run.tick(data,time.time())
        if done or started-last>=10:
            publish(run,ROOT)
            last=started
        if done:
            run.db.close()
            return
        time.sleep(max(.1,1-(time.monotonic()-started)))


if __name__=='__main__':
    main()
