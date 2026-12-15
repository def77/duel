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
    bought=s in ('both','exposed','duel')
    why=WHY.get(s,'')
    if t.get('reason')=='odds':
        why='Коэффициент Duel снизился'
    if t.get('reason')=='end':
        why='Эксперимент завершился во время проверки'
    live=s in ('book','duel','exposed') or (pair and t['release']>now)
    failed=s not in ('book','duel','both')
    a=t['exchange'] if bought else None
    b=t['hedge'] if pair else None
    return dict(at=t['at'],start=t['start'],title=t['title'],mode='Лайв' if t['live'] else 'Прематч',
                status=s,label=LABELS[s],why=why,active=live,failed=failed,
                venue='Predict.fun' if t['venue']=='predict' else 'Polymarket',
                a=t['teams'][i],b=t['teams'][1-i],exchange=a,duel=b,
                avg=t['avg'] if bought else None,fee=t['fee'] if bought else None,
                shares=t['shares'] if bought else None,odds=t['odds'],final=t.get('finalOdds'),
                total=a+(b or 0) if bought else None,profit=t.get('profit'),
                risk=a if s in ('duel','exposed') else 0,roi=t['roi'],budget=t.get('budget',100),
                bought=t.get('bought'),checked=t.get('checked'),release=t.get('release'),
                planA=t.get('planA',None if bought else t.get('exchange')),
                planB=t.get('planB',None if bought else t.get('hedge')))


def snapshot():
    path=paper.ROOT/'week.sqlite3'
    if not path.is_file():
        return dict(rows=[],info=None)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('BEGIN')
        info=json.loads(db.execute('SELECT body FROM run WHERE id=1').fetchone()[0])
        trades=[json.loads(r[0]) for r in db.execute('SELECT body FROM attempts')]
    now=min(time.time(),info['end'])
    info.update(bank=paper.BANK,free=paper.available(trades,now),
                done=info['last']>=info['end'],stale=time.time()-info['last']>60 and info['last']<info['end'])
    return dict(info=info,rows=[view(t,now) for t in sorted(trades,key=lambda t:-t['at'])])


def excel_row(r):
    def dt(k):
        return r[k]/86400+25569+3/24 if r[k] is not None else None
    def cash(k):
        return r[k]/100 if r[k] is not None else None
    return [dt('at'),r['title'],r['mode'],r['label'],r['why'],r['venue'],r['a'],
            r['avg']*100 if r['avg'] is not None else None,cash('exchange'),r['fee'],r['b'],
            r['odds'],r['final'] if r['status']=='both' else None,cash('duel'),cash('total'),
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
