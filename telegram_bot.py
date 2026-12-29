"""Private Telegram companion for the existing localhost Edgeflow scanner."""
import json
import math
import sys
from urllib.error import HTTPError
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import build_opener, HTTPRedirectHandler, Request

# The isolated systemd Python (-I) omits this application's directory.
sys.path.append(str(Path(__file__).resolve().parent))
import scanner
import journal
from subscriptions import Access, PLANS, date, describe

VENUES = {'poly':('Polymarket','https://polymarket.com/event/'),
          'predict':('Predict.fun','https://predict.fun/market/')}
HELP = ('Edgeflow · /site — вход на сайт через Telegram\n/settings — фильтры\n'
        '/now — текущие вилки\n/journal — журнал и расчёт исходов\n'
        '/budget 100 — бюджет в $\n/roi 0,5 — порог в процентах\n'
        '/pause — пауза уведомлений\n/resume — включить\n/status — состояние')
GAMES={'cs2':'CS2','dota2':'Dota 2','val':'Valorant','lol':'LoL','codmw':'CoD','rl':'Rocket League','hok':'HoK','mlbb':'MLBB','nba':'NBA','nhl':'NHL','soccer':'Футбол','tennis':'Теннис'}
CHOICES={'venue':{'both':'Обе','poly':'Polymarket','predict':'Predict.fun'},
         'mode':{'':'Все','0':'Прематч','1':'Лайв'},
         'role':{'taker':'Тейкер','maker':'Мейкер','improve':'Мейкер +1 шаг'}}
NUMBERS={'roi':('Порог %',0,100000),'budget':('Бюджет $',1,1000000),
         'minimum':('Мин. сумма $',0,1000000),'limit':('Лимит Duel $',0,1000000)}
MENU = dict(keyboard=[['/now','/journal'],['⚙ Настройки','/status'],['/pause','/resume']],resize_keyboard=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


http = build_opener(NoRedirect)


def request(url,data=None,timeout=6):
    body = None if data is None else json.dumps(data).encode()
    req = Request(url,body,{'Content-Type':'application/json','X-Scan':'1'})
    with http.open(req,timeout=timeout) as response:
        return json.load(response)


def telegram(token,method,**params):
    result = request('https://api.telegram.org/bot'+token+'/'+method,params,params.get('timeout',0)+7)
    if not result.get('ok'):
        raise ValueError('Telegram')
    return result['result']


def local(path,data=None):
    return request('http://127.0.0.1:3000/'+path,data)


def owner_message(msg,uid):
    chat=msg.get('chat',{})
    return chat.get('type')=='private' and chat.get('id')==uid and msg.get('from',{}).get('id')==uid


def signals(data,s,now):
    rows=[]
    for m in data.get('items',[]):
        if m.get('error') or m.get('venue') not in VENUES:
            continue
        if s['venue'] not in ('both',m['venue']) or (m.get('game') or m['slug'].split('-')[0]) not in s['games']:
            continue
        if s['mode'] and bool(int(s['mode']))!=m['live']:
            continue
        for i,x in enumerate(m.get('values',[])):
            maker=s['role']!='taker'
            if not x or x.get('role')!=('maker' if maker else 'taker'):
                continue
            if x.get('state')!=('maker' if maker else 'confirmed') or x['total']+1e-8<s['minimum']:
                continue
            until=min(x['bookTime']+(10 if x.get('sourceTime') else 20),m['stamp']+(5 if m['live'] else 12))
            if not maker:
                until=min(until,x['verifiedUntil'])
            if not m['live']:
                until=min(until,m['start'])
            if now>=until or x['profit']<=0 or x['roi']+1e-9<s['roi']:
                continue
            rows.append((f"{m['venue']}-{m['id']}-{i}-{s['role']}",m,i,x.copy(),until))
    return sorted(rows,key=lambda s:-s[3]['roi'])


def book_for(m,x):
    return dict(asks=[dict(price=p,size=n) for p,n in x['asks']],
                bids=[dict(price=p,size=n) for p,n in x.get('bids',[])],
                predict=m['venue']=='predict',timestamp=x['bookTime']*1000,
                min_order_size=x['minimum'],tick_size=x.get('tick',.01))


def resized(signal,budget,settings):
    key,m,i,x,until=signal
    if budget==settings['budget']:
        return signal
    y=scanner.quote(book_for(m,x),m['odds'][1-i],budget,x['feeRate'],settings['roi'],
                    settings['limit'] or None,settings['role'])
    if not y or y['total']+1e-8<settings['minimum'] or y['profit']<=0 or y['roi']+1e-9<settings['roi']:
        return None
    return key,m,i,dict(x,**y,estimate=True,requested=budget),until


def depth(m,i,x):
    if x['role']=='maker':
        return f"В очереди по этой цене · {x['queued']:,.2f} долей\nМаксимум зависит от исполнения заявки."
    if not x.get('asks'):
        return 'Нет данных о глубине стакана.'
    book=book_for(m,x)
    odds=m['odds'][1-i]
    limit=x.get('limit')
    def capacity(roi):
        result=scanner.calculate(book,odds,1000000,x['feeRate'],roi,limit)
        return math.floor(result['capacity']*100+1e-7)/100 if result else 0
    maximum=capacity(0)
    label='от $1 000 000' if maximum>=1000000 else f"${maximum:,.2f}"
    text=(f"По {x['bestAsk']*100:g} ¢ доступно {x['topSize']:,.2f} долей\n"
          f"Макс. в плюс по стакану · {label}")
    if x.get('threshold'):
        text+=f"\nПри ROI ≥ {x['threshold']:g}% · ${capacity(x['threshold']):,.2f}"
    return text+('\nУчтён лимит Duel $'+f'{limit:g}' if limit else '\nЛимит Duel неизвестен.')


def card(signal,ref):
    _,m,i,x,_=signal
    name,base=VENUES[m['venue']]
    a,b=m['teams'][i],m['teams'][1-i]
    cost=x['pm']+x['fee']
    odds=m['odds'][1-i]
    mode='Лайв' if m['live'] else 'Прематч'
    stamp=time.strftime('%H:%M:%S',time.gmtime(m['stamp']+10800))
    role='Мейкер · исполнение не гарантировано' if x['role']=='maker' else 'Тейкер'
    age=max(0,int(time.time()-x.get('since',time.time())))
    icon='🟡' if x.get('estimate') or x['role']=='maker' else '🟢'
    if x.get('estimate'):
        role+=f" · пересчёт по снимку до ${x['requested']:g}"
    text=(f"{icon} +{x['roi']:.2f}% · расчёт +${x['profit']:.2f}\n"
          f"{m['title'][:240]}\n{mode} · {role} · {stamp} МСК\nВозраст сигнала на момент расчёта · {age} с\n\n"
          f"{name} · {a} · {x['avg']*100:.2f} ¢ · ${cost:.2f}\n"
          f"Duel · {b} · ×{odds:g} · ${x['duel']:.2f}\n"
          f"Всего ${x['total']:.2f} · комиссия ${x['fee']:.2f} включена\n"
          f"{depth(m,i,x)}\n"
          "Сверь цены и лимиты перед ставкой.")
    links=[dict(text=name+' ↗',url=base+quote(m['slug'],safe=''))]
    path=m.get('duelPath') or ''
    if re.fullmatch(r'/[a-zA-Z0-9_/-]+-\d+',path):
        links.append(dict(text='Duel ↗',url='https://duel.com/sports?bt-path='+path))
    buttons=[links,[dict(text='↻ Обновить кэфы',callback_data='refresh:'+ref),
                    dict(text='Изменить сумму',callback_data='size:'+ref)],
             [dict(text='В журнал',callback_data='save:'+ref)]]
    draft=dict(match=(m['title']+' · '+a if m.get('game')=='soccer' else a+' · '+b)[:240],market=m.get('market','Победитель серии'),a=name,b='Duel',
               mode='live' if m['live'] else 'pre',status='open',pa=0,pb=0,
               sa=round(cost*100),sb=round(x['duel']*100),oa=round(x['shares']/cost*1e6),
               ob=round(odds*1e6),memo=f'TG {ref} · {role} · комиссия {x["fee"]:.2f} включена')
    return text,dict(inline_keyboard=buttons),draft


def profit(row):
    k=row['status']
    if k not in ('a','b','manual'):
        return 0
    payout=row['pa']+row['pb'] if k=='manual' else (row['s'+k]*row['o'+k]+500000)//1000000
    return payout-row['sa']-row['sb']


class Bot:
    def __init__(self,config,path):
        self.guest=config.get('guest',False)
        self.uid=config['uid']
        self.token=config['token']
        self.path=path
        self.s=dict(budget=100,roi=.5,minimum=0,limit=0,venue="both",games=list(GAMES),mode="",role="taker",paused=False,seen={},drafts={},offset=config['offset'])
        if path.exists():
            saved=json.loads(path.read_text())
            if saved.get('uid')==self.uid and saved.get('bot')==config['bot']:
                self.s.update(saved)
                self.s['offset']=max(config['offset'],self.s['offset'])
        self.s.update(uid=self.uid,bot=config['bot'])
        self.last=0
        self.births={}

    def persist(self):
        tmp=self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.s,ensure_ascii=False))
        tmp.replace(self.path)

    def send(self,text,buttons=None):
        delay=1.05-(time.monotonic()-self.last)
        if delay>0:
            time.sleep(delay)
        result=telegram(self.token,'sendMessage',chat_id=self.uid,text=text,reply_markup=buttons or MENU)
        self.last=time.monotonic()
        return result["message_id"]

    def scan(self,fetch=None):
        params=dict(direct=True,stream=True,venue='both',game=self.s['games'][0] if len(self.s['games'])==1 else 'all',mode='',
                               role=self.s['role'],budget=self.s['budget'],
                               limit=self.s['limit'] or None,threshold=self.s['roi'])
        data=fetch(params) if fetch else local('scan',params)
        now=time.time()
        rows=signals(data,self.s,now)
        self.births={key:self.births.get(key,now) for key,*_ in rows}
        for key,_,_,x,_ in rows:
            x.setdefault('since',self.births[key])
        return rows,data

    def edit(self,draft,text,buttons):
        delay=1.05-(time.monotonic()-self.last)
        if delay>0:
            time.sleep(delay)
        telegram(self.token,'editMessageText',chat_id=self.uid,message_id=draft['message'],
                 text=text,reply_markup=buttons)
        self.last=time.monotonic()

    def archive(self,draft,reason):
        text='⚪ '+reason+'\nАрхивный снимок\n'+draft['text'].removeprefix('🟢 ').removeprefix('🟡 ')
        self.edit(draft,text,draft['buttons'])
        draft['archived']=True
        self.persist()

    def monitor(self,rows,data,now):
        active={r[0]:r for r in rows}
        for draft in self.s['drafts'].values():
            if draft.get('archived') or not draft.get('message') or now<draft.get('retry',0):
                continue
            signal=active.get(draft['key'])
            if signal and signal[1]['slug']==draft['slug'] and resized(signal,draft['amount'],self.s):
                draft.pop('missing',None)
                continue
            if now-draft.setdefault('missing',now)<8:
                continue
            if draft['filters']!=self.filters():
                reason='Изменились фильтры'
            elif draft['venue'] not in data.get('venues',{}):
                reason='Нет свежих данных'
            else:
                reason='Вилка больше не подтверждается' if draft['filters']['role']=='taker' else 'Заявка больше не проходит фильтры'
            try:
                self.archive(draft,reason)
            except HTTPError as exc:
                if exc.code in (400,403):
                    draft['archived']=True
                else:
                    draft['retry']=now+30
            break  # Limit Telegram edits per polling cycle.

    def filters(self):
        return {k:self.s[k] for k in ('role','venue','mode','budget','roi','limit','minimum')} | dict(games=self.s['games'][:])

    def refresh(self,ref,amount=None):
        d=self.s['drafts'].get(ref)
        if not d or not d.get('message') or time.time()-d['at']>=86400:
            return self.send('Карточка устарела. Запроси /now.')
        rows,data=self.scan()
        signal=next((r for r in rows if r[0]==d['key'] and r[1]['slug']==d['slug']),None)
        if not signal:
            if not d.get('archived'):
                self.archive(d,'Нет свежей вилки по текущим фильтрам')
            return self.send('Сейчас вилка недоступна по выбранным фильтрам.')
        amount=d['amount'] if amount is None else amount
        if amount<self.s['minimum']:
            return self.send('Сумма меньше минимума из /settings.')
        result=resized(signal,amount,self.s)
        if not result or result[3]['total']+1e-8<self.s['minimum']:
            return self.send('Для этой суммы нет расчёта по фильтрам. Попробуй другую сумму.')
        text,buttons,row=card(result,ref)
        if time.time()+max(0,1.05-(time.monotonic()-self.last))>=result[-1]:
            return self.send('Котировка устарела. Обнови ещё раз.')
        if text==d['text'] and not d.get('archived'):
            return self.send('Цена и расчёт не изменились.')
        self.edit(d,text,buttons)
        d.update(text=text,buttons=buttons,row=row,archived=False,amount=amount,filters=self.filters())
        d.pop('missing',None)
        self.persist()
        if d.get('saved'):
            self.send('Карточка обновлена. Сохранённая запись в журнале осталась прежней.')

    def notify(self,manual=False,fetch=None):
        try:
            rows,data=self.scan(fetch)
        except (OSError,json.JSONDecodeError):
            rows,data=[],dict(error='Нет связи со сканером.')
        now=time.time()
        seen=self.s['seen']
        active={s[0] for s in rows}
        self.s['seen']={k:t for k,t in seen.items() if k in active or now-t<120}
        drafts=self.s['drafts']
        self.s['drafts']={k:v for k,v in drafts.items() if now-v['at']<86400}
        self.monitor(rows,data,now)
        if self.s['paused'] and not manual:
            return
        for key in active.intersection(self.s['seen']):
            self.s['seen'][key]=now
        sent=0
        for signal in rows:
            key=signal[0]
            if not manual and key in self.s['seen']:
                continue
            ref=secrets.token_hex(7)
            text,buttons,row=card(signal,ref)
            if time.time()+max(0,1.05-(time.monotonic()-self.last))>=signal[-1]:
                continue
            mid=self.send(text,buttons)
            self.s['drafts'][ref]=dict(at=now,row=row,message=mid if isinstance(mid,int) else None,
                text=text,buttons=buttons,key=key,amount=self.s['budget'],filters=self.filters(),
                slug=signal[1]['slug'],venue=signal[1]['venue'])
            self.s['seen'][key]=now
            self.persist()
            sent+=1
            if sent>=(5 if manual else 1):
                break
        if manual and not sent:
            self.send(data.get('error') or 'Сейчас нет свежих вилок по фильтру.\n'+data.get('note',''))

    def ledger(self,change=None):
        if self.guest:
            return journal.ledger(change,database=self.path.with_suffix('.sqlite3'))
        return local('api/journal') if change is None else local('api/journal',change)

    def journal(self,page=0):
        rows=self.ledger()['rows']
        opened=[r for r in rows if r['status']=='open']
        text=[f"Журнал · открыто {len(opened)} из {len(rows)}",
              f"Итог закрытых за всё время {sum(map(profit,rows))/100:+.2f} USDT"]
        buttons=[]
        for r in opened[page*5:page*5+5]:
            text.append(f"#{r['id']} {r['match']} · {(r['sa']+r['sb'])/100:.2f} USDT")
            buttons.append([dict(text=f"#{r['id']} · {r['match'][:36]} · исход",callback_data=f"pick:{r['id']}:{r['rev']}")])
        if len(opened)>(page+1)*5:
            buttons.append([dict(text='Дальше',callback_data=f'page:{page+1}')])
        if not opened:
            for r in rows[:5]:
                text.append(f"#{r['id']} {r['match']} · {profit(r)/100:+.2f} USDT")
        self.send('\n'.join(text),dict(inline_keyboard=buttons) if buttons else MENU)

    def action(self,action):
        parts=action.split(':')
        if parts[0]=='refresh':
            return self.refresh(parts[1])
        if parts[0]=='size':
            self.s['input']=action
            return self.send('Введи бюджет для этой карточки от 1 до 1 000 000 $. Общий бюджет не изменится. /cancel — отменить.')
        if parts[0] in ('set','game','number','toggle'):
            return self.change(parts)
        if parts[0]=='page':
            return self.journal(int(parts[1]))
        rows=self.ledger()['rows']
        if parts[0]=='save':
            draft=self.s['drafts'].get(parts[1])
            if not draft or time.time()-draft['at']>=86400:
                return self.send('Снимок устарел. Добавь запись на сайте.')
            if draft.get('saved') or any(r['memo']==draft['row']['memo'] for r in rows):
                return self.send('Уже добавлено в журнал.')
            when=time.strftime('%Y-%m-%dT%H:%M',time.gmtime(time.time()+10800))
            self.ledger(dict(action='save',row=dict(draft['row'],when=when)))
            draft['saved']=True
            self.persist()
            return self.send('Снимок добавлен в журнал. Ставки не размещались.')
        row=next((r for r in rows if str(r['id'])==parts[1] and str(r['rev'])==parts[2] and r['status']=='open'),None)
        if not row:
            return self.send('Запись уже изменилась. Открой /journal.')
        if parts[0]=='pick':
            options=[('a',row['a']),('b',row['b']),('void','Возврат обеих')]
            buttons=[[dict(text=label,callback_data=f"close:{row['id']}:{row['rev']}:{k}") for k,label in options]]
            return self.send(f"#{row['id']} {row['match']}\nГде выиграла ставка?",dict(inline_keyboard=buttons))
        if parts[0]=='close' and parts[3] in ('a','b','void'):
            row['status']=parts[3]
            self.ledger(dict(action='save',id=row['id'],rev=row['rev'],row=row))
            self.send(f"Закрыто #{row['id']} · {profit(row)/100:+.2f} USDT")

    def settings(self):
        def button(label,command,active=False):
            return dict(text=('✓ ' if active else '')+label,callback_data=command)
        s=self.s
        buttons=[]
        for field,choices in CHOICES.items():
            buttons.append([button(v,f'set:{field}:{k}',s[field]==k) for k,v in choices.items()])
        games=[button(v,'game:'+k,k in s['games']) for k,v in GAMES.items()]
        buttons.extend([games[:3],games[3:6],games[6:8],games[8:10],games[10:],[button('Все игры','game:all',len(s['games'])==len(GAMES))]])
        nums=[button(label+' · '+('нет' if k=='limit' and not s[k] else f'{s[k]:g}'),'number:'+k)
              for k,(label,_,_) in NUMBERS.items()]
        buttons.extend([nums[:2],nums[2:],[button('Включить уведомления' if s['paused'] else 'Пауза','toggle')]])
        self.send('Настройки Telegram · ✓ выбрано\nМожно выбрать несколько игр. '
                  'Минимальная сумма — на обе площадки вместе.\n'
                  'Тейкер — только подтверждённые вилки. Мейкер — расчёт при исполнении заявки.',
                  dict(inline_keyboard=buttons))

    def change(self,parts):
        s=self.s
        s.pop('input',None)
        if parts[0]=='set':
            _,field,value=parts
            if value not in CHOICES[field]:
                return
            s[field]=value
        elif parts[0]=='game':
            game=parts[1]
            if game=='all':
                s['games']=list(GAMES)
            elif game in GAMES:
                if game in s['games'] and len(s['games'])==len(GAMES):
                    s['games']=[game]
                elif game in s['games'] and len(s['games'])>1:
                    s['games'].remove(game)
                elif game not in s['games']:
                    s['games'].append(game)
        elif parts[0]=='number':
            label,low,high=NUMBERS[parts[1]]
            s['input']=parts[1]
            return self.send(f'{label} · введи число от {low} до {high}.'+
                             (' 0 — без лимита.' if parts[1]=='limit' else '')+' /cancel — отменить')
        elif parts[0]=='toggle':
            s['paused']=not s['paused']
        self.settings()

    def handle(self,update):
        cb=update.get('callback_query')
        if cb:
            msg=cb.get('message',{})
            if not owner_message({'chat':msg.get('chat',{}),'from':cb.get('from',{})},self.uid):
                return
            telegram(self.token,'answerCallbackQuery',callback_query_id=cb['id'])
            return self.action(cb['data'])
        msg=update.get('message',{})
        if not owner_message(msg,self.uid):
            return
        text=msg.get('text','').strip()
        cmd,_,arg=text.partition(' ')
        field=self.s.pop('input',None)
        if cmd=='/start':
            self.send(HELP+'\n/access — мой доступ'+('' if self.guest else '\n/admin — управление доступом\n/sim — отчёт симулятора'))
            return self.settings()
        if cmd in ('/settings','/cancel') or text=='⚙ Настройки':
            return self.settings()
        if cmd=='/now':
            return self.notify(True)
        if cmd=='/journal':
            return self.journal()
        if cmd in ('/pause','/resume'):
            self.s['paused']=cmd=='/pause'
            return self.send('Уведомления приостановлены.' if self.s['paused'] else 'Уведомления включены.')
        if cmd=='/status':
            rows,data=self.scan()
            lines=['Пауза' if self.s['paused'] else 'Уведомления включены',f'Вилок по фильтру · {len(rows)}']
            for v,(name,_) in VENUES.items():
                lines.append(name+' · совпало '+str(data.get('venues',{}).get(v,{}).get('found','—')))
            return self.send('\n'.join(lines+[data.get('error') or data.get('note','')]))
        if cmd.lstrip('/') in NUMBERS and cmd.startswith('/'):
            field=cmd[1:]
        elif field and not text.startswith('/'):
            arg=text
        else:
            return self.send(HELP)
        if field.startswith('size:'):
            arg=arg.strip().replace(',','.')
            if not re.fullmatch(r'\d{1,7}(?:\.\d{1,2})?',arg) or not 1<=float(arg)<=1000000:
                return self.action(field)
            return self.refresh(field.split(':')[1],float(arg))
        _,lo,hi=NUMBERS[field]
        arg=arg.strip().replace(',','.')
        if not re.fullmatch(r'\d{1,7}(?:\.\d{1,2})?',arg) or not lo<=float(arg)<=hi:
            return self.change(['number',field])
        value=float(arg)
        if (field=='budget' and value<self.s['minimum']) or (field=='minimum' and value>self.s['budget']):
            return self.send('Минимальная сумма не может превышать бюджет. Открой /settings.')
        self.s[field]=value
        self.settings()


def button(text,action):
    return dict(text=text,callback_data='admin:'+action)


def plan_buttons(prefix):
    return [[button(PLANS['friend'],prefix+'friend')],
            [button(PLANS[k],prefix+k) for k in ('7','30','90')],
            [button(PLANS['forever'],prefix+'forever')]]


def sim_text(r):
    def money(amount):
        return f"${amount/100:,.2f}" if amount is not None else '—'
    stamp=time.strftime('%d.%m %H:%M:%S',time.gmtime(r['at']+10800))
    lines=[f"{stamp} МСК · {r['sequence']} · {r['label']}",r['title'][:140]]
    exchange=money(r['exchange']) if r['exchange'] is not None else 'нет покупки'
    if r['avg'] is not None:
        exchange+=f" · {100*r['avg']:.2f} ¢"
    duel=(f"{money(r['duel'])} · ×{r['final']:g}" if r['duel'] is not None
          else f"нет ставки · сигнал ×{r['odds']:g}")
    lines.extend([f"{r['venue']} · {r['a'][:65]} · {exchange}",f"Duel · {r['b'][:65]} · {duel}"])
    if r['profit'] is not None:
        lines.append(f"Всего {money(r['total'])} · расчёт {r['profit']/100:+.2f} USD")
    if r['risk']:
        lines.append('Под риском '+money(r['risk']))
    if r['why']:
        lines.append(r['why'])
    return '\n'.join(lines)


def send_export(bot):
    with http.open('http://127.0.0.1:3000/api/simulator.xlsx',timeout=20) as res:
        payload=res.read()
    if not payload.startswith(b'PK'):
        raise ValueError('Excel')
    boundary=secrets.token_hex(18)
    body=(f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{bot.uid}\r\n'
          f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="Edgeflow-sim.xlsx"\r\n'
          'Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n').encode()
    req=Request('https://api.telegram.org/bot'+bot.token+'/sendDocument',
                body+payload+f'\r\n--{boundary}--\r\n'.encode(),
                {'Content-Type':'multipart/form-data; boundary='+boundary})
    with http.open(req,timeout=25) as res:
        if not json.load(res).get('ok'):
            raise ValueError('Telegram')


class Hub:
    games=GAMES
    site=None

    def __init__(self,config,root):
        self.config=config
        self.owner=Bot(config,root/'settings.json')
        self.root=root/f"members-{config['bot']}-{config['uid']}"
        self.root.mkdir(mode=0o700,exist_ok=True)
        self.access=Access(self.root/'access.json')
        self.members={}
        self.next_sim=0
        self.cache={}

    def member(self,uid):
        if uid==self.owner.uid:
            return self.owner
        if uid not in self.members:
            config=dict(self.config,uid=uid,guest=True)
            self.members[uid]=Bot(config,self.root/f'{uid}.json')
        return self.members[uid]

    def panel(self,action):
        parts=action.split(':')
        if parts[0]=='invite':
            return self.owner.send('Выбери доступ. Ссылку сможет активировать один человек в течение суток.',
                                   dict(inline_keyboard=plan_buttons('issue:')))
        if parts[0]=='issue' and parts[1] in PLANS:
            username=telegram(self.owner.token,'getMe')['username']
            code,until=self.access.issue(parts[1])
            return self.owner.send(f"{PLANS[parts[1]]}\nАктивация до {date(until)}\n"
                                   f"https://t.me/{username}?start=join_{code}")
        if parts[0] in ('user','set'):
            uid=int(parts[1])
            user=self.access.users.get(str(uid))
            if not user:
                return self.owner.send('Пользователь не найден.')
            if parts[0]=='set':
                if not self.access.grant(uid,parts[3],int(parts[2])):
                    return self.owner.send('Доступ уже изменился. Открой /admin.')
                user=self.access.users[str(uid)]
            prefix=f"set:{uid}:{user['rev']}:"
            keys=plan_buttons(prefix)
            if self.access.active(uid):
                keys.append([button('Отключить доступ',prefix+'off')])
            keys.append([button('К списку','list:0')])
            return self.owner.send(f"{user['name']} · ID {uid}\n{describe(user)}\n"
                                   "Дни добавляются к активному сроку. Выбор дней заменит бессрочный доступ.",
                                   dict(inline_keyboard=keys))
        page=int(parts[1]) if parts[0]=='list' else 0
        users=list(self.access.users.items())[::-1]
        keys=[[button('Создать приглашение','invite')]]
        for uid,user in users[page*8:page*8+8]:
            label=describe(user).replace('Подписка до ','до ').replace(' МСК','')
            keys.append([button(f"{user['name'][:18]} · {label}",'user:'+uid)])
        nav=[]
        if page:
            nav.append(button('Назад',f'list:{page-1}'))
        if len(users)>page*8+8:
            nav.append(button('Дальше',f'list:{page+1}'))
        if nav:
            keys.append(nav)
        count=sum(self.access.active(k) for k,_ in users)
        self.owner.send(f'Доступ · активно {count} из {len(users)}\nВыбери пользователя для продления или отключения.',
                        dict(inline_keyboard=keys))

    def simulation(self,cmd,page=0,arg=''):
        if cmd=='/simalerts':
            if arg in ('on','off'):
                self.owner.s['simAlerts']=arg=='on'
                self.owner.s['simAfter']=time.time()
                self.owner.persist()
            state='включены' if self.owner.s.get('simAlerts',True) else 'выключены'
            return self.owner.send(f'Уведомления симулятора {state}.\n/simalerts on · /simalerts off')
        if cmd=='/simpre':
            import paper
            return self.owner.send(paper.summary(prematch=True))
        if cmd=='/simpast':
            import simlog
            return self.owner.send(simlog.past_report(local))
        if cmd=='/sim':
            import paper
            keys=[[dict(text=label,callback_data='simulation:'+command+':0') for label,command in group]
                  for group in [[('История','history'),('Открытые','live')],[('Неудачные','failed'),('Excel ↓','export')]]]
            return self.owner.send(paper.summary()+'\n/simpre — только прематч\n/simpast — итоги прошлых тестов\n/simalerts — уведомления',dict(inline_keyboard=keys))
        data=local('api/simulator')
        if not data['info']:
            return self.owner.send('Симулятор ещё не запускался.')
        if cmd=='/simexport':
            return send_export(self.owner)
        labels={'/simhistory':'История','/simlive':'Открытые позиции','/simfailed':'Неудачные попытки'}
        rows=[r for r in data['rows'] if cmd=='/simhistory' or r['active' if cmd=='/simlive' else 'failed']]
        total=max(1,(len(rows)+3)//4)
        page=min(max(0,page),total-1)
        text=f"Симулятор · {labels[cmd]} · {len(rows)} · {page+1}/{total}"
        if data['info']['stale']:
            text+='\n⚠ Нет свежих данных'
        for r in rows[page*4:page*4+4]:
            text+='\n\n'+sim_text(r)
        buttons=[dict(text=label,callback_data=f'simulation:{cmd[4:]}:{p}')
                 for p,label in ((page-1,'← Назад'),(page+1,'Дальше →')) if 0<=p<total]
        self.owner.send(text,dict(inline_keyboard=[buttons]) if buttons else MENU)

    def sim_alerts(self):
        state=self.owner.s
        now=time.time()
        if 'simAfter' not in state:
            state['simAfter']=now
            self.owner.persist()
        if not state.get('simAlerts',True) or now<self.next_sim:
            return
        self.next_sim=now+5
        data=local('api/simulator')
        if not data.get('info'):
            self.next_sim=now+60
            return
        sent=state.setdefault('simSent',{})
        for r in reversed(data['rows']):
            if r['status'] not in ('both','exposed') or r['checked']<=state['simAfter']:
                continue
            key=json.dumps([r['order'],r['at'],r['title'],r['venue'],r['a']])
            if key in sent:
                continue
            self.owner.send('Симулятор · виртуальная сделка\n'+sim_text(r))
            sent[key]=now
            self.owner.persist()
            self.next_sim=now+1
            break

    def dispatch(self,update):
        cb=update.get('callback_query')
        msg=cb.get('message',{}) if cb else update.get('message',{})
        sender=(cb or msg).get('from',{})
        uid=sender.get('id')
        if type(uid) is not int or uid<=0 or not owner_message({'from':sender,'chat':msg.get('chat',{})},uid):
            return
        admin=uid==self.owner.uid
        text=msg.get('text','').strip() if not cb else ''
        cmd,_,arg=text.partition(' ')
        action=cb.get('data','') if cb else ''
        if self.site and (cmd=='/site' or (cmd=='/start' and arg=='site')) and (admin or self.access.active(uid)):
            link=self.site.issue(uid)
            return telegram(self.owner.token,'sendMessage',chat_id=uid,disable_web_page_preview=True,
                            text='Личный вход в Edgeflow на 5 минут. Открой ссылку на нужном устройстве. Никому её не пересылай.\n'+link)
        if cmd in ('/sim','/simpre','/simpast','/simhistory','/simlive','/simfailed','/simexport','/simalerts') or action.startswith('simulation:'):
            if not admin:
                return
            try:
                if cb:
                    telegram(self.owner.token,'answerCallbackQuery',callback_query_id=cb['id'])
                    _,name,page=action.split(':')
                    return self.simulation('/sim'+name,int(page))
                return self.simulation(cmd,arg=arg)
            except Exception:
                return self.owner.send('Отчёт недоступен. Проверь службы edgeflow и edgeflow-paper.')
        if action.startswith('admin:') or cmd in ('/invite','/admin'):
            if cb:
                telegram(self.owner.token,'answerCallbackQuery',callback_query_id=cb['id'])
            if admin:
                self.panel(action[6:] if cb else cmd[1:])
            return
        if not admin and not self.access.active(uid):
            if cb:
                return telegram(self.owner.token,'answerCallbackQuery',callback_query_id=cb['id'],
                                text='Нет активного доступа',show_alert=True)
            name='@'+sender['username'] if sender.get('username') else sender.get('first_name') or str(uid)
            if cmd=='/start' and re.fullmatch(r'join_[A-Za-z0-9_-]{32}',arg) and self.access.redeem(uid,name,arg[5:]):
                bot=self.member(uid)
                bot.send('Доступ активирован · '+describe(self.access.users[str(uid)])+
                         '\nЖурнал и настройки личные. /help — команды.'+('\n/site — войти на сайт' if self.site else ''))
                bot.settings()
            elif cmd in ('/start','/access','/site') or str(uid) in self.access.users:
                user=self.access.users.get(str(uid))
                status=describe(user) if user else 'Нужно приглашение администратора.'
                telegram(self.owner.token,'sendMessage',chat_id=uid,text=status+'\nЕсли ссылка не сработала, запроси новую.')
            return
        bot=self.member(uid)
        if cmd=='/access':
            return bot.send('Администратор · /admin' if admin else describe(self.access.users[str(uid)]))
        if cmd=='/start' and arg.startswith('join_'):
            return bot.send('Доступ уже активен. Ссылка не использована. /access')
        try:
            bot.handle(update)
        except Exception:
            bot.send('Команда не выполнена. Проверь /status или /journal.')
        finally:
            bot.persist()

    def scan(self,params):
        key=tuple(sorted(params.items()))
        now=time.monotonic()
        ts,data=self.cache.get(key,(0,None))
        if data is None or now-ts>=1:
            data=local('scan',params)
            self.cache[key]=(time.monotonic(),data)
        return data

    def notify(self):
        self.cache.clear()
        for uid in [self.owner.uid,*map(int,self.access.users)]:
            if uid!=self.owner.uid and not self.access.active(uid):
                continue
            try:
                bot=self.member(uid)
                if not bot.s['paused'] or any(d.get('message') and not d.get('archived') for d in bot.s['drafts'].values()):
                    bot.notify(fetch=self.scan)
            except HTTPError as exc:
                if exc.code==403:
                    bot.s['paused']=True
                    bot.persist()
                print('Ошибка уведомления HTTP',exc.code,flush=True)
            except Exception as exc:
                print('Ошибка уведомления',type(exc).__name__,flush=True)

    def run(self):
        while True:
            try:
                updates=telegram(self.owner.token,'getUpdates',offset=self.owner.s['offset'],timeout=1,limit=10,
                                 allowed_updates=['message','callback_query'])
                for update in updates:
                    try:
                        self.dispatch(update)
                    except Exception as exc:
                        print('Ошибка команды',type(exc).__name__,flush=True)
                    self.owner.s['offset']=update['update_id']+1
                    self.owner.persist()
                self.notify()
                try:
                    self.sim_alerts()
                except Exception as exc:
                    self.next_sim=time.time()+30
                    print("Ошибка отчёта",type(exc).__name__,flush=True)
            except Exception as exc:
                print('Ошибка подключения',type(exc).__name__,flush=True)
                time.sleep(3)


if __name__=='__main__':
    config=json.loads((Path(os.environ['CREDENTIALS_DIRECTORY'])/'telegram.json').read_text())
    hub=Hub(config,Path(os.environ['STATE_DIRECTORY']))
    if os.environ.get('EDGEFLOW_SITE'):
        import web_access
        hub.site=web_access.start(hub,os.environ['EDGEFLOW_SITE'],os.environ['EDGEFLOW_BOT_NAME'])
    hub.run()
