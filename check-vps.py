"""Verify what the local running Edgeflow actually serves, without credentials."""
import json
import time
from urllib.request import Request, urlopen


def check(base='http://127.0.0.1:3000'):
    for attempt in range(10):
        try:
            with urlopen(base+'/',timeout=3) as response:
                html=response.read()
            break
        except OSError:
            if attempt==9:
                raise SystemExit('Нет ответа Edgeflow. Проверь systemctl status edgeflow')
            time.sleep(1)
    if b'id="feedStatus"' not in html or b'app.js?v=liquidity1' not in html:
        raise SystemExit('Сервер отдаёт старый интерфейс')
    print('Edgeflow liquidity1 · Обе площадки', flush=True)
    data=dict(venue='both',direct=True,stream=True,game='all',mode='',role='taker',budget=100,threshold=0)
    request=Request(base+'/scan',json.dumps(data).encode(),{'Content-Type':'application/json','X-Scan':'1'})
    for attempt in range(16):
        with urlopen(request,timeout=10) as response:
            result=json.load(response)
        stats=result.get('venues',{})
        counts={v:sum(1 for m in result.get('items',[]) if m['venue']==v and any(m.get('values',[])))
                for v in stats}
        if (attempt>=6 and len(stats)==2 and all(counts.values())) or attempt==15:
            break
        time.sleep(2)
    for v,name in [('poly','Polymarket'),('predict','Predict.fun')]:
        if v in stats:
            health=stats[v].get('health',{})
            ms=health.get('rest')
            print(name,'· совпало',stats[v]['found'],'· с ценами',counts[v],
                  '· перепроверено',health.get('rechecked',0),
                  '· WS', 'подключён' if stats[v]['ws'] else 'отключён',
                  '· REST',f'{ms} мс' if ms is not None else '—')
            for game,label in [('nba','NBA'),('nhl','NHL'),('soccer','Футбол'),('tennis','Теннис')]:
                rows=[m for m in result['items'] if m['venue']==v and m.get('game')==game]
                priced=[m for m in rows if any(m.get('values',[]))]
                print(' ',label,'· матчей с ценами',len({m['duelPath'] for m in priced}),
                      '· рынков с ценами',len(priced),'из',len(rows))
            if health and v=='poly':
                print('Duel · время ответа, мс · прематч',health['duel']['pre'],'· лайв',health['duel']['live'])
        else:
            print(name,'· нет свежих данных')
    print(result.get('error') or result.get('note') or '')


if __name__=='__main__':
    check()
