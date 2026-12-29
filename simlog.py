"""Read-only views over the paper simulation. Amounts are cents unless labelled."""
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import time
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

import paper

LABELS={'book':'Проверка стакана','duel':'Ожидание Duel','both':'Обе стороны',
        'exposed':'Только биржа','funds':'Нет средств','rounding':'Округление',
        'price':'Цена изменилась','depth':'Мало ликвидности','timeout':'Нет подтверждения'}
WHY={'funds':'Свободного банка не хватило','rounding':'Размер или доходность после округления ниже условий',
     'depth':'Не хватило долей по выбранной цене','price':'Ухудшились условия до покупки',
     'timeout':'Нет свежего подтверждения стакана','exposed':'Duel не подтвердил новую цену'}


def view(t,now):
    s=t['status']
    i=t['side']
    pair=s=='both'
    reverse=t.get('order')=='duel'
    pending=s in ('duel','exposed')
    bought=pair or t.get('reason')=='partial' or (pending and not reverse)
    label=LABELS[s]
    if reverse:
        label={'book':'Проверка Duel','duel':'Ожидание биржи','exposed':'Только Duel'}.get(s,label)
    why=WHY.get(s,'')
    if reverse and s=='timeout':
        why='Нет свежей линии или стакана'
    if reverse and s=='exposed':
        why=WHY.get(t.get('reason'),'Стакан не обновился после ставки Duel')
    if t.get('protection'):
        label='Защитный выкуп' if pair else 'Частичное покрытие'
        why=(f"Polymarket · куплено {t['shares']:.2f} из {t['size']:.2f} долей · "
             f"исходный лимит {100*t['limit']:.2f} ¢ · худший расчёт ${t['worst']/100:+.2f}")
    if t.get('reason')=='odds':
        why='Коэффициент Duel снизился'
    if t.get('reason')=='kickoff':
        why='Начало матча · исполнение остановлено'
    if t.get('reason')=='end':
        why='Эксперимент завершился во время проверки'
    live=s in ('book','duel','exposed') or (pair and t['release']>now)
    failed=s not in ('book','duel','both')
    a=t['exchange'] if bought else None
    b=t['hedge'] if pair or (pending and reverse) else None
    return dict(protection=bool(t.get('protection')),game=t.get('game','esports'),at=t['at'],start=t['start'],title=t['title'],mode='Лайв' if t['live'] else 'Прематч',
                order=t.get('order','legacy'),sequence='Duel → Биржа' if reverse else 'Биржа → Duel',
                slip=100*(t['avg']-t['signalAvg']) if bought and 'signalAvg' in t else None,
                accepted=t.get('accepted'),status=s,label=label,why=why,active=live,failed=failed,
                venue='Predict.fun' if t['venue']=='predict' else 'Polymarket',
                a=t['teams'][i],b=t['teams'][1-i],exchange=a,duel=b,
                avg=t['avg'] if bought else None,fee=t['fee'] if bought else None,
                shares=t['shares'] if bought else None,odds=t['odds'],final=t.get('finalOdds'),
                total=(a or 0)+(b or 0) if bought or b else None,profit=t.get('profit'),
                risk=paper.exposure(t) if pending else 0,roi=t['roi'],budget=t.get('budget',100),
                bought=t.get('bought'),checked=t.get('checked'),release=t.get('release'),
                planA=t.get('planA',None if bought else t.get('exchange')),
                planB=t.get('planB',None if bought else t.get('hedge')))


def snapshot(legacy=False,previous=False,life=False,prematch=False):
    old=paper.ROOT/'week.sqlite3'
    pair=paper.ROOT/'comparison.sqlite3'
    current=paper.ROOT/paper.CURRENT
    if prematch:
        path=paper.ROOT/paper.PREMATCH
    elif legacy or previous:
        path=old if legacy else pair
    else:
        path=current if current.is_file() else pair if pair.is_file() else old
    if not path.is_file():
        return dict(rows=[],info=None)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('BEGIN')
        info=json.loads(db.execute('SELECT body FROM run WHERE id=1').fetchone()[0])
        trades=[json.loads(r[0]) for r in db.execute('SELECT body FROM attempts')]
        if (path==current or prematch) and life:
            game='game' if any(r[1]=='game' for r in db.execute('PRAGMA table_info(lifetimes)')) else "'esports' AS game"
            cursor=db.execute(f'SELECT venue,stage,title,team,start,last,peak,status,{game} FROM lifetimes ORDER BY start DESC')
            names=[c[0] for c in cursor.description]
            info['lifetimes']=[dict(zip(names,row)) for row in cursor]
    now=info['last']
    info.update(bank=paper.BANK,free=paper.available(trades,now),
                done=info['last']>=info['end'],stale=time.time()-info['last']>60 and info['last']<info['end'])
    if path!=old:
        info['previous']=path==current and pair.is_file()
        info.pop('free')
        info['legacy']=old.exists()
        info['models']={order:paper.metrics((t for t in trades if t['order']==order),now)
                        for order in ('exchange','duel')}
    return dict(info=info,rows=[view(t,now) for t in sorted(trades,key=lambda t:-t['at'])])


def excel_row(r):
    def dt(k):
        return r[k]/86400+25569+3/24 if r[k] is not None else None
    def cash(k):
        return r[k]/100 if r[k] is not None else None
    return [dt('at'),r['title'],r['mode'],r['sequence']+' · '+r['label'],r['why'],r['venue'],r['a'],
            r['avg']*100 if r['avg'] is not None else None,cash('exchange'),r['fee'],r['b'],
            r['odds'],r['final'] if r['duel'] is not None else None,cash('duel'),cash('total'),
            cash('profit'),cash('risk'),r['roi']/100,dt('bought'),dt('checked'),dt('release'),
            r['budget'],cash('planA'),cash('planB'),dt('start'),r['shares']]


def export(rows):
    # Populate the styled template with numeric cells and literal strings only.
    main='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    ET.register_namespace('x',main)
    tag='{'+main+'}'
    output=BytesIO()
    template=Path(__file__).parent/'edge'/'simulation.xlsx'
    with ZipFile(template) as src, ZipFile(output,'w',ZIP_DEFLATED) as dst:
        for path in src.namelist():
            content=src.read(path)
            if path=='xl/worksheets/sheet1.xml':
                sheet=ET.fromstring(content)
                data=sheet.find(tag+'sheetData')
                styles=[c.get('s','0') for c in data[1]]
                data.remove(data[1])
                for n,item in enumerate(rows,2):
                    row=ET.SubElement(data,tag+'row',r=str(n),ht='22',customHeight='1')
                    for j,v in enumerate(excel_row(item)):
                        if v is None:
                            continue
                        cell=ET.SubElement(row,tag+'c',r=chr(65+j)+str(n),s=styles[j])
                        if isinstance(v,str):
                            cell.set('t','inlineStr')
                            ET.SubElement(ET.SubElement(cell,tag+'is'),tag+'t').text=re.sub(r'[\x00-\x1f]',' ',v)
                        else:
                            ET.SubElement(cell,tag+'v').text=str(v)
                sheet.insert(list(sheet).index(data)+1,ET.Element(tag+'autoFilter',ref=f'A1:Z{len(rows)+1}'))
                content=ET.tostring(sheet,encoding='utf-8',xml_declaration=True)
            dst.writestr(path,content)
    return output.getvalue()


def past_report(fetch):
    """Use read-only snapshots, including when called by the isolated Telegram service."""
    lines=[]
    for title,query in [('Прошлый парный тест','previous'),('Первый эксперимент','legacy')]:
        try:
            data=fetch('api/simulator?'+query+'=1')
        except (OSError,ValueError,sqlite3.Error,TypeError,KeyError):
            lines.append(title+' · не удалось прочитать архив')
            continue
        info=data.get('info')
        if not info:
            lines.append(title+' · нет архива')
            continue
        state='завершён' if info['done'] else 'нет обновлений' if info['stale'] else 'идёт'
        lines.extend([title+' · '+state,
                      f"{paper.clock(info['start'])} → {paper.clock(info['last'])} МСК",
                      f"Опросов {info['polls']} · ошибок {info['errors']} · неполных {info['partial']}"])
        for order,label in ([('exchange','Биржа → Duel'),('duel','Duel → Биржа')]
                            if query=='previous' else [('legacy','Биржа → Duel')]):
            rows=[r for r in data['rows'] if query=='legacy' or r['order']==order]
            pairs=[r for r in rows if r['status']=='both']
            volume=sum(r['total'] for r in pairs)
            profit=sum(r['profit'] for r in pairs)
            risk=sum(r['risk'] for r in rows)
            roi=f'{100*profit/volume:+.2f}%' if volume else '—'
            lines.extend([label+f" · пар {len(pairs)} из {len(rows)} попыток",
                          f"Оборот пар ${volume/100:,.2f} · ROI {roi} · расчёт ${profit/100:+,.2f}",
                          f"С риском {sum(r['risk']>0 for r in rows)} · ${risk/100:,.2f} · худший итог ${(profit-risk)/100:+,.2f}"])
        lines.append('')
    return '\n'.join(lines+['Виртуальные расчёты. Модели сравниваются отдельно.'])


if __name__=='__main__':
    print(past_report(lambda path:snapshot(legacy='legacy=1' in path,previous='previous=1' in path)))
