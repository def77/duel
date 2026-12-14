"""One private ledger per Edgeflow installation. Amounts in USDT cents."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

DB = Path(__file__).parent / 'work' / 'journal.sqlite3'


def validate(row):
    if not isinstance(row, dict):
        raise ValueError
    fields = ('match', 'market', 'a', 'b', 'memo')
    result = {}
    for key in fields:
        value = row.get(key, '')
        if not isinstance(value, str) or len(value) > (240 if key in ('match','memo') else 64):
            raise ValueError
        result[key] = value.strip()
        if not result[key] and key != 'memo':
            raise ValueError
    if result['a'].casefold() == result['b'].casefold():
        raise ValueError
    for key, choices in [('status', ('open','a','b','void','manual')), ('mode', ('live','pre'))]:
        if row.get(key) not in choices:
            raise ValueError
        result[key] = row[key]
    when = row.get('when')
    if not isinstance(when,str) or datetime.strptime(when,'%Y-%m-%dT%H:%M').isoformat(timespec='minutes') != when:
        raise ValueError
    result['when'] = when
    for key in ('sa','sb','oa','ob','pa','pb'):
        n = row.get(key)
        odds = key.startswith('o')
        if type(n) is not int or not (1000000 if odds else 0) <= n <= (1000000000 if odds else 10000000000):
            raise ValueError
        result[key] = n
    if not (result['sa'] or result['sb']):
        raise ValueError
    return result


def ledger(change=None, *, database=None):
    path = DB if database is None else database
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS bets (id INTEGER PRIMARY KEY AUTOINCREMENT, rev INTEGER, body TEXT)')
        if change is not None:
            if not isinstance(change,dict):
                raise ValueError
            key,rev = change.get('id'),change.get('rev')
            if key is not None and any(type(v) is not int or not 1 <= v < 2**63 for v in (key,rev)):
                raise ValueError
            if change.get('action')=='delete' and key is not None:
                cur=db.execute('DELETE FROM bets WHERE id=? AND rev=?',(key,rev))
            elif change.get('action')=='save':
                body=json.dumps(validate(change.get('row')),ensure_ascii=False)
                if key is None:
                    cur=db.execute('INSERT INTO bets (rev,body) VALUES(1,?)',(body,))
                else:
                    cur=db.execute('UPDATE bets SET body=?,rev=rev+1 WHERE id=? AND rev=?',(body,key,rev))
            else:
                raise ValueError
            if not cur.rowcount:
                return {'error':'Запись уже изменена. Обновите страницу.'}
        return {'rows':[dict(json.loads(body),id=k,rev=v) for k,v,body in db.execute('SELECT id,rev,body FROM bets ORDER BY id DESC')]}
