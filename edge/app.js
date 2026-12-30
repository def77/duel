const $=id=>document.getElementById(id)
const icon=k=>'<svg class="icon" aria-hidden="true"><use href="#i-'+k+'"/></svg>'
document.querySelectorAll('i').forEach(el=>el.outerHTML=icon(el.textContent))
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const fmt=n=>n.toFixed(2),cash=n=>'$'+fmt(n),pct=n=>(n>0?'+':'')+fmt(n)+'%',cent=n=>Number((n*100).toFixed(2))+' ¢'
const time=(t,sec=false)=>new Date(t).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit',second:sec?'2-digit':undefined,timeZone:'Europe/Moscow'})
const date=t=>new Date(t).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit'})
const sports={nba:'NBA',nhl:'NHL',soccer:'Футбол',tennis:'Теннис'}
const codes={...sports,cs2:'CS2',val:'Valorant',dota2:'Dota 2',lol:'LoL',rl:'Rocket League',codmw:'Call of Duty',hok:'Honor of Kings',mlbb:'Mobile Legends'}
const paths={val:'M2 5l11 14H8L2 12ZM22 5v7l-4 5h-5Z',dota2:'M2 2L22 22H2ZM9 2H22V15Z',lol:'M5 2H13L11 5V17H20L18 22H5L7 19V5Z',cs2:'M1 4H12V8H5V16H12V20H1ZM14 4H23V13H18V16H23V20H14V10H19V8H14Z'}
function game(k){
 const c=({val:'#ff5368',dota2:'#ff795a',cs2:'#f2ab43',lol:'#56cfff'})[k]||'#afa1ff'
 return '<span class="game" style="color:'+c+';background:'+c+'19">'+(paths[k]?'<svg width="20" height="20" viewBox="0 0 24 24"><path d="'+paths[k]+'" fill="currentColor"/></svg>':esc(k.toUpperCase().slice(0,3)))+'</span>'
}
const names={scan:'Сканер вилок',history:'История',alerts:'Сигналы'}
const account=window.edgeAccount
const prefix=account&&!account.admin?'user-'+account.uid+'-':''
const getSaved=(k,d)=>{try{return account?.settings[k]??JSON.parse(localStorage.getItem(prefix+'edge-'+k))??d}catch{return d}}
function save(k,v){
 if(account&&k!=='history')window.saveSetting(k,v)
 try{localStorage.setItem(prefix+'edge-'+k,JSON.stringify(v))}catch{$('notice').textContent='Браузер не смог сохранить историю.'}}
let prefs={minLiquidity:0,...getSaved('prefs',{bank:100,threshold:0,minSize:0,limit:''})}
let archive=getSaved('history',[]),current=[],visible=[],last=null,selected='',tab='scan',mode=getSaved('matchStage','all'),sort='roi',dir=-1
$('hideLoss').checked=getSaved('lossFilter','hide')==='hide'
$('hideLoss').onchange=()=>{
 save('lossFilter',$('hideLoss').checked?'hide':'show')
 render()
}
const inStage=(r,stage=mode)=>stage==='all'||(stage==='live')===Boolean(r.live)
const signalCount=()=>current.filter(r=>inStage(r)&&signal(r)&&!stale(r)).length
let paused=false,busy=false,next=0,generation=0,previous=new Set(),sound=false,ctx,failed=false
const venueChoice=new URLSearchParams(location.search).get('venue')||getSaved('venueMode','both')
if([...$('venue').options].some(o=>o.value===venueChoice))$('venue').value=venueChoice
const venueName=v=>v==='both'?'Обе площадки':v==='predict'?'Predict.fun':'Polymarket'
function matchLinks(r){
 const base=r.venue==='predict'?'https://predict.fun/market/':'https://polymarket.com/event/'
 const link=(url,label)=>'<a target="_blank" rel="noopener noreferrer" href="'+esc(url)+'">'+label+' ↗</a>'
 const duel=/^[/][a-zA-Z0-9_/-]+-\d+$/.test(r.duelPath)?link('https://duel.com/sports?bt-path='+r.duelPath,'Duel.com'):'<small>Нет ссылки Duel</small>'
 return '<div class="matchLinks flex">'+link(base+encodeURIComponent(r.slug),venueName(r.venue))+duel+'</div>'
}
$('role').value=getSaved('role','taker')
function setLabels(){
 $('bankBtn').textContent='Бюджет $'+prefs.bank
 $('thresholdBtn').textContent='Порог '+prefs.threshold+'%'+(prefs.minLiquidity?' · от $'+prefs.minLiquidity:'')
}
setLabels()
const stale=r=>Date.now()>=r.until
const confirmed=r=>r.x.state==='confirmed'&&Date.now()<r.x.verifiedUntil*1000&&!stale(r)
const liquid=r=>!prefs.minLiquidity||(availableUSD(r)??0)+1e-9>=prefs.minLiquidity
const signal=r=>liquid(r)&&(confirmed(r)||r.x.state==='maker')&&r.x.profit>0&&r.x.roi+1e-9>=prefs.threshold&&r.x.total+1e-8>=prefs.minSize
const role=r=>r.x.role==='maker'?'Мейкер':'Тейкер'
const rowName=r=>r.code==='soccer'?r.title.split(' · ').slice(2).join(' · ')+' · '+r.pm:r.pm+' · '+r.du
const stat=(a,b)=>'<div class="flex between stat"><small>'+esc(a)+'</small><b>'+esc(b)+'</b></div>'
function chart(r){
 const bids=r.x.role==='maker',levels=bids?r.x.bids:r.x.asks
 if(!levels?.length)return ''
 let sum=0
 const cum=levels.map(a=>sum+=a[1])
 const points=cum.map((v,j)=>[Math.round(4+311*(j+1)/levels.length),Math.round(81-74*v/sum)])
 const d='M4 81 '+points.map(([x,y])=>'H'+x+'V'+y).join(' ')
 return '<div class="flex between axis"><small>Глубина '+(bids?'покупок':'продаж')+'</small><small>'+Math.round(sum).toLocaleString('ru')+' долей</small></div>'+
 '<svg class="chart" viewBox="0 0 320 88" preserveAspectRatio="none"><defs><linearGradient id="depth'+r.at+'" x2="0" y2="1"><stop stop-color="var(--green,#49e4b7)" stop-opacity=".28"/><stop offset="1" stop-color="var(--green,#49e4b7)" stop-opacity="0"/></linearGradient></defs><path d="M0 20H320M0 41H320M0 62H320" stroke="var(--grid,#30414b)" stroke-dasharray="4 4"/><path d="'+d+' V88H4Z" fill="url(#depth'+r.at+')"/><path d="'+d+'" stroke="var(--green,#49e4b7)" fill="none" stroke-width="2.3"/><circle cx="315" cy="7" r="4" fill="var(--green,#49e4b7)"/></svg>'+
 '<div class="flex between axis"><small>'+cent(levels[0][0])+'</small><small>Накопленный объём</small><small>'+cent(levels.at(-1)[0])+'</small></div>'
}
function leg(name,team,price,cost){
 return '<div class="flex between stat"><div class="flex leg"><span class="logo '+(name==='Duel'?'duel':'')+'">'+name[0]+'</span><div class="leg"><b>'+name+'</b><small>'+esc(team)+' · '+price+'</small></div></div><b>'+cash(cost)+'</b></div>'
}
const seconds=t=>Math.max(0,Math.floor(t/1000))+' с'
function stateLabel(r){
 if(r.archived)return 'Архив'
 if(stale(r))return 'Устарела'
 if(r.manual)return r.x.role==='maker'?'Расчёт мейкера':'Расчёт без подтверждения'
 if(r.x.role==='maker')return 'Мейкер'
 if(r.x.state==='gone')return 'Исчезла'
 if(!r.x.since)return ''
 return (confirmed(r)?'Подтверждена':'Проверяется')+' · '+seconds(Date.now()-r.x.since*1000)
}
function freshness(r){
 if(!r.stamp)return ''
 const now=r.archived?r.at:Date.now()
 const age=t=>seconds(now-t*1000)
 return '<div class="freshness"><span class="'+(confirmed(r)&&!r.archived?'green':'')+'">'+stateLabel(r)+'</span><span>'+venueName(r.venue)+' '+(r.transport||'')+' '+bookAge(r)+(r.x.sourceTime?' · Метка биржи '+age(r.x.sourceTime):'')+' · Duel '+age(r.stamp)+'</span></div>'
}
let dialogKey='',lastArchive=0,dialogRow,customAmount=false,bookPrice=null,through=false,bookSide=null,byShares=false,savedBudget=''

// Size the selected direction against the current book, independent of scanner settings.
function sizeOrder(r,amount,maker,price=null,cumulative=false,quantity=null){
 const x=r.x, cap=+r.limit>0?+r.limit*r.odds:Infinity
 const fills=[]
 let shares=0,pm=0,fee=0,worstAsk=0
 if(maker){
  const bid=price??x.avg
  if(!(bid>0&&bid<x.bestAsk&&x.bestAsk<1)||!x.bids?.length||x.bids[0][0]>=x.bestAsk)return null
  if(price!==null&&!x.bids.some(([p,n])=>p===bid&&n>0))return null
  if(x.tick&&Math.abs(bid/x.tick-Math.round(bid/x.tick))>1e-7)return null
  shares=Math.floor(Math.min(quantity??(amount/(bid+1/r.odds)),cap)*100+1e-9)/100
  pm=shares*bid
 }else{
  for(const [p,n] of x.asks){
   if(price!==null&&(cumulative?p>price:p!==price))continue
   if(!(p>0&&p<1&&n>0))continue
   const f=x.feeRate*(r.venue==='predict'?Math.min(p,1-p):p*(1-p))
   const left=amount-pm-fee-shares/r.odds
   const take=Math.min(n,cap-shares,left/(p+f+1/r.odds))
   if(take<=1e-10)break
   fills.push([p,take])
   shares+=take;pm+=take*p;fee+=take*f;worstAsk=p
   if(take<n)break
  }
 }
 if(!shares||shares+1e-9<x.minimum||((!maker||r.venue==='predict')&&pm<1-1e-9))return null
 const duel=shares/r.odds,total=pm+fee+duel,avg=pm/shares
 return {fills,shares,pm,fee,duel,total,avg,profit:shares-total,roi:100*(shares/total-1),
         bestAsk:x.bestAsk,worstAsk,slippage:worstAsk?avg-x.bestAsk:0}
}
function resizeOrder(r,amount,price=null,cumulative=false,side=r.x.role,quantity=null){
 const maker=side==='maker'
 if(quantity!==null){
  if(!maker||!(quantity>0))return null
  amount=quantity*((price??r.x.avg)+1/r.odds)
  if(amount>1000000)return null
 }
 const sized=sizeOrder(r,amount,maker,price,cumulative,quantity)
 if(!sized)return null
 const x={...r.x,...sized,role:side,state:null,since:null,verifiedUntil:null}
 if(maker){
  x.bid=x.bids[0][0]
  if(price!==null)x.queued=x.bids.reduce((sum,[p,n])=>sum+(p===price?n:0),0)
  const taker=sizeOrder(r,amount,false)
  x.takerRoi=taker?.roi;x.takerTotal=taker?.total
 }
 let notice=''
 if(amount-x.total>(maker ? .02 : .005)){
  const limited=+r.limit>0&&+r.limit-x.duel<.01
  notice=(limited?'Лимит Duel':'Доступный объём в стакане')+' ограничивает сумму до '+cash(x.total)+'.'
 }
 return {...r,x,role:price===null?r.role:side,manual:amount,notice,price,cumulative}
}
let journalQuote
function openCalculation(r){
 journalQuote=r
 dialogKey=r.key;dialogRow=r;customAmount=false;bookPrice=null;through=false;bookSide=null;byShares=false
 const box=$('detail')
 box.classList.remove('amountInvalid')
 box.innerHTML=detail(r,true)
 if(r.x.feeRate!=null){
  box.firstElementChild.insertAdjacentHTML('beforeend',
   '<div class="amountEdit"><label for="forkAmount" id="amountLabel">Сумма вилки</label><button type="button" id="unitSwitch" hidden>По долям</button><div class="amountBox"><span id="amountUnit">$</span><input id="forkAmount" type="text" inputmode="decimal" autocomplete="off" maxlength="12" aria-describedby="amountMessage"></div><button type="button" id="amountReset">Сбросить</button></div>')
  box.firstElementChild.insertAdjacentHTML('afterend','<div id="amountMessage" role="status"></div>')
  const field=$('forkAmount')
  field.value=fmt(r.x.total)
  field.onfocus=()=>field.select()
  field.oninput=()=>{if(!byShares)customAmount=true;updateDetail(dialogRow)}
  field.onkeydown=e=>{if(e.key==='Enter')field.blur()}
  $('unitSwitch').hidden=r.x.role!=='maker'
  $('unitSwitch').onclick=()=>{
   if(!byShares){
    savedBudget=field.value
    field.value=journalQuote?fmt(journalQuote.x.shares):''
    byShares=true
   }else restoreBudget()
   updateDetail(dialogRow)
   field.focus();field.select()
  }
  $('amountReset').onclick=()=>{byShares=false;customAmount=false;bookSide=null;bookPrice=null;through=false;document.activeElement.blur();updateDetail(dialogRow)}
 }
 openDialog('detail')
 const asks=box.querySelector('.takerBook .depthList')
 if(asks)asks.scrollTop=asks.scrollHeight
}
function restoreBudget(){
 if(byShares)$('forkAmount').value=savedBudget
 byShares=false
}
function updateDetail(r){
 dialogRow=r
 const box=$('detail'),field=$('forkAmount')
 if(!field)return
 const side=bookSide||r?.x.role||journalQuote?.x.role
 const maker=side==='maker'
 $('unitSwitch').hidden=!maker&&!byShares
 $('unitSwitch').textContent=byShares?'По сумме':'По долям'
 $('amountLabel').textContent=byShares?'Количество':'Сумма вилки'
 $('amountUnit').textContent=byShares?'шт.':'$'
 box.querySelector('.tiny').textContent='Расчёт · '+(maker?'Мейкер'+(!bookSide&&r?.role==='improve'?' +1 шаг':''):'Тейкер')
 let message='',shown=r
 if(!r)message='Котировка временно недоступна. Ждём обновления.'
 else if(customAmount||byShares||bookPrice!==null){
  const raw=field.value.trim().replace(',','.'),amount=Number(raw)
  if(!/^\d+([.]\d{0,2})?$/.test(raw)||(byShares?amount<=0:amount<1||amount>1000000))
   message=byShares?'Введите количество долей с точностью до сотых.':'Введите от $1 до $1 000 000, до двух знаков после запятой.'
  else{
   shown=resizeOrder(r,amount,bookPrice,through,side,byShares?amount:null)
   if(!shown){
    const levels=maker?r.x.bids:r.x.asks
    const available=levels.some(([p])=>through?p<=bookPrice:p===bookPrice)
    if(byShares&&amount*((bookPrice??r.x.avg)+1/r.odds)>1000000)message='Сумма вилки превышает $1 000 000.'
    else if(bookPrice!==null&&!available)message='По выбранной цене нет заявок. Выберите другой уровень.'
    else if(maker&&r.x.bids[0]?.[0]>=r.x.bestAsk)message='Цены пересеклись. Ждём обновления стакана.'
    else message='Суммы или доступного объёма недостаточно для минимальной заявки.'
   }
  }
 }else if(document.activeElement!==field)field.value=fmt(r.x.total)
 field.setAttribute('aria-invalid',String(!!message&&!!r&&shown!==null))
 $('amountMessage').textContent=message
 box.classList.toggle('amountInvalid',!!message)
 const scroll=box.scrollTop
 const asks=box.querySelector('.takerBook .depthList')
 const offset=asks?asks.scrollHeight-asks.clientHeight-asks.scrollTop:0
 const bidScroll=box.querySelector('.makerBook .depthList')?.scrollTop||0
 const focused=document.activeElement?.dataset
 const params=box.querySelector('.params')
 if(message){
  // Never leave an old quote or its confirmation on screen after liquidity vanishes.
  params.innerHTML=r?depthPanel(r,true):''
  box.querySelector('.summary').querySelectorAll(':scope > :not(.hero)').forEach(el=>el.remove())
 }else{
  const fragment=document.createElement('template')
  fragment.innerHTML=detail(shown,true,true)
  for(const cls of ['.summary','.params'])box.querySelector(cls).replaceWith(fragment.content.querySelector(cls))
 }
 journalQuote=message?null:shown
 const sells=box.querySelector('.takerBook .depthList'),buys=box.querySelector('.makerBook .depthList')
 if(sells)sells.scrollTop=sells.scrollHeight-sells.clientHeight-offset
 if(buys)buys.scrollTop=bidScroll
 if(focused?.price)box.querySelector('[data-price="'+focused.price+'"]')?.focus({preventScroll:true})
 if(focused?.priceMode)box.querySelector('[data-price-mode="'+focused.priceMode+'"]')?.focus({preventScroll:true})
 box.scrollTop=scroll
}
function depthPanel(r,unavailable=false){
 const x=r.x,asks=x.asks||[],bids=x.bids||[]
 const maker=(bookSide||x.role)==='maker',enabled=x.feeRate!=null
 const selected=bookPrice!==null&&enabled
 const queued=maker&&selected?bids.find(([price])=>price===bookPrice)?.[1]:0
 const copySize=queued>=.01?'<button type="button" data-queue="'+queued+'" title="Подставить число долей из очереди">Подставить '+fmt(queued)+' долей</button>':''
 const controls=selected?'<div class="priceModes flex">'+
  (maker?'<strong>Лимит '+cent(bookPrice)+'</strong>'+copySize:
   '<button data-price-mode="exact" aria-pressed="'+!through+'">Только '+cent(bookPrice)+'</button>'+
   '<button data-price-mode="through" aria-pressed="'+through+'">До '+cent(bookPrice)+'</button>')+
  '<button data-price-mode="auto">Авто</button></div>':''
 const hint=!enabled?'Снимок без пересчёта':maker?'В очереди — заявки других покупателей. Расчёт при полном исполнении.':
  !selected?'Нажмите на цену сверху для покупки сразу или снизу для расчёта лимитной заявки.':
  through?'Покупка от лучшей цены до выбранной включительно.':'Расчёт по одной цене. На бирже возможно исполнение дешевле.'
 const preview=selected&&!unavailable?'<div class="depthResult flex between"><span>'+cent(x.avg)+' × '+fmt(x.shares)+' долей</span><b class="'+(x.profit>0?'green':'red')+'">'+pct(x.roi)+' · '+(x.profit<0?'−':'+')+cash(Math.abs(x.profit))+'</b></div>':''
 let remaining=x.shares
 const fills=new Map(maker||unavailable?[]:x.fills||asks.map(([p,n])=>{
  const used=Math.min(n,remaining);remaining-=used;return [p,used]
 }))
 function side(levels,isBid){
  const max=Math.max(...levels.map(a=>a[1]),1)
  const kind=isBid?'maker':'taker'
  const title=isBid?'Мейкер':'Тейкер'
  const rows=levels.map(([v,n])=>{
   const pressed=selected&&bookSide===kind&&bookPrice===v
   const used=isBid?(maker&&!unavailable&&Math.abs(v-x.avg)<1e-9?x.shares:0):fills.get(v)||0
   return '<button type="button" class="depth'+(used?' used':'')+'" data-side="'+kind+'" '+(enabled?'data-price="'+v+'"':'disabled')+
    ' aria-label="'+title+' · '+cent(v)+' · '+fmt(n)+(isBid?' в очереди':' доступно')+'" aria-pressed="'+pressed+'" style="--n:'+n/max*100+'%"><span>'+cent(v)+'</span><b>'+fmt(n)+'</b><span class="fillQty">'+(used?fmt(used):'—')+'</span></button>'
  })
  if(!isBid)rows.reverse()
  const labels='<div class="depthLabels"><strong>'+title+'</strong><span>'+(isBid?'В очереди':'Доступно')+'</span><span>'+(isBid?'Моя заявка':'К покупке')+'</span></div>'
  return '<section class="'+kind+'Book">'+labels+'<div class="depthList">'+(rows.join('')||'<small>Нет заявок</small>')+'</div></section>'
 }
 const spread=asks.length&&bids.length?cent(asks[0][0]-bids[0][0]):'—'
 return '<h2>Стакан</h2>'+controls+'<p>'+hint+'</p>'+preview+
  '<div class="orderDepth splitDepth">'+side(asks,false)+'<div class="spread">Спред '+spread+'</div>'+side(bids,true)+'</div>'
}
function detail(r,expanded=false,bodyOnly=false){
 const x=r.x,maker=x.role==='maker',color=x.roi>0?'green':'red'
 const warning=maker?'Расчёт при полном исполнении заявки. Цена на Duel может измениться.':'Объём ограничен стаканом. Сверьте правила расчёта на обеих площадках.'
 const header='<div class="flex between"><span class="tiny">Расчёт · '+role(r)+(r.role==='improve'?' +1 шаг':'')+'</span><button class="'+(expanded?'close':'plain')+'" '+(expanded?'':'data-expand')+' title="'+(expanded?'Закрыть':'Развернуть')+'">'+icon(expanded?'x':'expand')+'</button></div>'
 return (bodyOnly?'':header)+
 '<div class="summary"><div class="hero"><h3>'+esc(rowName(r))+'</h3><p>'+esc(codes[r.code]||r.code)+'　/　'+esc(r.format)+'　/　'+(r.live?'Лайв':date(r.start)+' в '+time(r.start)+' МСК')+'</p></div>'+
 '<div class="flex between '+color+'"><div class="big">'+pct(x.roi)+'</div><div class="profit">'+(x.profit>0?'+':'−')+cash(Math.abs(x.profit))+'</div></div>'+
 (r.notice?'<p class="sizeWarning">'+esc(r.notice)+'</p>':'')+
 '<p class="hint age warning" data-until="'+r.until+'">'+(stale(r)?'Архивная цена · ':'Снимок · ')+date(r.at)+' '+time(r.at,true)+' МСК</p><hr>'+
 freshness(r)+matchLinks(r)+chart(r)+'<hr>'+leg(venueName(r.venue),r.pm,cent(x.avg),x.pm+x.fee)+leg('Duel',r.du,'×'+fmt(r.odds),x.duel)+
 '<div class="bar" style="--part:'+100*(x.pm+x.fee)/x.total+'%"></div>'+(r.x.feeRate==null?stat('Всего',cash(x.total)):'<button type="button" class="editTotal flex between" data-edit-total title="Изменить сумму вилки"><span>Всего</span><b>'+cash(x.total)+' <span>✎</span></b></button>')+stat('Объём покупки',fmt(x.shares)+' долей')+stat('Комиссия в сумме покупки',cash(x.fee))+
 (maker?stat('Уже заявлено по цене',fmt(x.queued)+' долей'):stat('Проскальзывание',cent(x.slippage)))+
 '<p class="hint">'+warning+'</p>'+($('journalLink')?'<button class="journalSave" data-journal>＋ В журнал</button>':'')+'</div>'+
 (expanded?'<div class="params"><hr><h2>Параметры заявки</h2>'+stat('Площадка Duel · лимит',r.limit?cash(+r.limit):'Неизвестен')+
 (maker?stat('Лучшая покупка / продажа',cent(x.bid)+' / '+cent(x.bestAsk))+stat('Тейкер на том же снимке',x.takerRoi==null?'Нет объёма':pct(x.takerRoi)+' на '+cash(x.takerTotal)):stat('Лучшая / последняя цена',cent(x.bestAsk)+' / '+cent(x.worstAsk))+(r.manual?stat('Запрошено',cash(r.manual))+stat('Использовано',cash(x.total)):stat('Объём при пороге '+x.threshold+'%',cash(x.capacity))+stat('При расходе '+cash(x.fullTotal),pct(x.fullRoi))))+
 '<hr>'+depthPanel(r)+
 '<p>'+esc(r.title)+'</p></div>':
 '<button class="primary wide" data-expand>'+icon('calculator')+'Открыть расчёт</button>')
}
function healthPanel(venue){
 const ms=n=>Number.isFinite(n)?n+' мс':'—'
 let duel
 const cards=(venue==='both'?['poly','predict']:[venue]).map(v=>{
  const d=venue==='both'?last?.venues?.[v]:last,h=d?.health
  if(h)duel=h.duel
  const head='<section><b>'+venueName(v)+'</b>'
  if(!d)return head+(paused?'Пауза':failed?'Нет связи':'Ждём данные')+'</section>'
  const priced=last.items.filter(m=>(venue!=='both'||m.venue===v)&&m.values?.some(Boolean)).length
  const status=paused?'Пауза':!d.found?'Нет пар':d.ws?'WS подключён':'WS отключён'
  const meta=h?' · REST '+ms(h.rest)+' · Перепроверено '+h.rechecked+' · Переподключений '+h.reconnects:''
  return head+'<strong class="'+(priced?'green':'muted')+'">С ценами '+priced+' / '+d.found+'</strong><small>'+status+meta+'</small></section>'
 }).join('')
 return cards+(duel?'<section><b>Duel</b>Время ответа<small>Прематч '+ms(duel.pre)+' · Лайв '+ms(duel.live)+'</small></section>':'')
}
function bookAge(r){
 const age=seconds((r.archived?r.at:Date.now())-r.x.bookTime*1000)
 return (r.x.sourceTime?'Проверка ':'Стакан ')+age
}
function emptyMessage(){
 if(tab==='history')return archive.length?'Нет записей по выбранным фильтрам':'История пока пуста'
 if(failed)return 'Не удалось получить данные. Повторяем запрос…'
 if(!last)return paused?'Сканер на паузе':'Сверяем матчи и цены…'
 if(!last.found)return 'Совпадений с Duel пока нет. Смотрите расписание в деталях поиска.'
 if(!current.length)return 'Матчи совпали, но нет доступных расчётов. Проверьте стаканы в деталях поиска.'
 return tab==='alerts'?'Свежих сигналов по порогу нет':'Нет подходящих расчётов. Проверьте фильтры.'
}
// Asks are sorted and aggregated by scanner.price_books, before budget limits.
function availableUSD(r){
 const [price,size]=r.x.asks?.[0]||[]
 return price>0&&price<1&&size>0&&Number.isFinite(price*size)?price*size:null
}
function availabilityCell(r){
 const value=availableUSD(r)
 if(value===null)return '<span title="Нет объёма в стакане">—</span>'
 const [price,size]=r.x.asks[0]
 const hint=venueName(r.venue||'poly')+' · '+fmt(size)+' долей × '+cent(price)+' · без комиссии'
 return '<span title="'+esc(hint)+'">'+cash(value)+'</span>'
}
function render(){
 const venue=$('venue').value
 $('feedStatus').innerHTML=tab==='history'?'':healthPanel(venue)
 $('rows').dataset.venue=venue
 $('venueColumn').textContent=venue==='both'?'Площадка':venueName(venue)
 $('venueFooter').textContent=venue==='both'?'Polymarket / Predict.fun':venueName(venue)
 const query=$('query').value.toLowerCase().trim()
 const candidates=(tab==='history'?archive:current).filter(r=>(venue==='both'||(r.venue||'poly')===venue)&&(tab!=='alerts'||signal(r)&&!stale(r))&&($('game').value==='all'||($('game').value==='esports'&&!sports[r.code])||r.code===$('game').value)&&r.title.toLowerCase().includes(query))
 const matches=candidates.filter(liquid)
 const list=$('hideLoss').checked?matches.filter(r=>r.x.roi>=0):matches
 visible=list.filter(r=>inStage(r))
 const onlyLosses=!visible.length&&matches.some(r=>inStage(r))
 const lowLiquidity=!visible.length&&!onlyLosses&&candidates.some(r=>inStage(r))
 if(sort==='available')visible.sort((a,b)=>{
  const x=availableUSD(a),y=availableUSD(b)
  return x==null||y==null?Number(x==null)-Number(y==null):dir*(x-y)
 })
 else if(sort!=='time')visible.sort((a,b)=>dir*(a.x[sort]-b.x[sort]))
 const n= signalCount()
 $('badge').textContent=tab==='history'?visible.length+' записей':'Сигналы · '+n
 $('heading').textContent=names[tab]
 $('line').textContent=tab==='scan'?'Линия матчей':tab==='history'?'Последние расчёты':'По заданному порогу'
 $('when').textContent=tab==='history'?'Снимок':'Старт'
 $('counts').textContent=tab==='history'?'До 120 записей в этом браузере':last?.venues?['poly','predict'].map(v=>venueName(v)+' '+(last.venues[v]?.found??'…')).join(' · '):last?'Совпадений '+last.found+' · Проверено '+last.checked:'Поиск по двум площадкам'
 $('more').textContent=tab==='history'?'Очистить':'Детали поиска'
 for(const el of document.querySelectorAll('[data-tab]'))el.classList.toggle('chosen',el.dataset.tab===tab)
 for(const el of document.querySelectorAll('[data-mode]')){
  let key=el.dataset.mode
  el.classList.toggle('chosen',key===mode)
  el.setAttribute('aria-pressed',String(key===mode))
  el.textContent=({all:'Все',live:'Лайв',pre:'Прематч'})[key]+'  '+list.filter(r=>inStage(r,key)).length
 }
 $('roiSort').textContent='ROI'+(sort==='roi'?dir<0?' ↓':' ↑':'')
 $('volSort').textContent='Доступно'+(sort==='available'?dir<0?' ↓':' ↑':'')
 if(!visible.some(r=>r.key===selected))selected=visible[0]?.key
 const active=visible.find(r=>r.key===selected)
 $('rows').innerHTML=visible.map((r,j)=>{
  let old=stale(r),t=tab==='history'?time(r.at,true):r.live?'LIVE':time(r.start)
  return '<button class="tr '+(r.key===selected?'active':'')+'" data-index="'+j+'" title="'+esc(r.title)+'"><span class="team flex">'+game(r.code)+'<div><b>'+esc(rowName(r))+'</b><small>'+t+(tab==='history'?' · '+date(r.at):r.live?'':' · '+date(r.start))+' · '+role(r)+'</small><small class="life '+(confirmed(r)?'green':'')+'">'+[stateLabel(r),'<span data-book-age="'+j+'">'+bookAge(r)+'</span>'].filter(Boolean).join(' · ')+'</small></div></span><span class="'+(t==='LIVE'?'live':'muted')+'">'+(t==='LIVE'?'● ':'')+t+(tab==='history'?'<small class="subdate">'+date(r.at)+' · '+role(r)+'</small>':r.live?'':'<small class="subdate">'+date(r.start)+'</small>')+'</span><span>'+(venue==='both'?'<small class="exchange">'+venueName(r.venue)+'</small>':'')+fmt(r.x.shares/(r.x.pm+r.x.fee))+'</span><span>'+fmt(r.odds)+'</span>'+availabilityCell(r)+'<strong class="'+(old?'old':r.x.roi>0?'green':'red')+'">'+pct(r.x.roi)+(old?' *':'')+'</strong>'+icon('chevron-right')+'</button>'
 }).join('')||'<div class="empty">'+(lowLiquidity?'Нет вилок с ликвидностью от $'+prefs.minLiquidity+' по лучшей цене. Измените порог в настройках поиска.':onlyLosses?'Все подходящие вилки в минусе. Снимите галочку «Скрыть минусовые», чтобы их увидеть.':emptyMessage())+'</div>'
 $('side').innerHTML=active?detail(active):'<div class="empty">'+icon('calculator')+'<p>Выберите матч для расчёта</p></div>'
 if($('detail').open&&tab!=='history')updateDetail(current.find(r=>r.key===dialogKey))
 $('rows').dataset.expired=visible.filter(stale).length
 if(visible.some(stale))$('counts').textContent+=' · * Цена устарела'
}
function openDialog(id,html){
 const el=$(id)
 if(html)el.innerHTML=html
 if(!el.open)el.showModal()
 el.scrollTop=0
}
function reset(){lastArchive=0;generation++;previous.clear();current=[];last=null;render();next=0;if(!busy)scan()}
function labels(){
 $('toggle').innerHTML=icon(paused?'play':'pause')+(paused?'Запустить':'Пауза')
 $('status').classList.toggle('off',failed||paused)
 $('status').textContent=failed?'Ошибка':paused?'Пауза':busy?'Обновление':'Подключено'
 $('refresh').disabled=busy
 $('refresh').firstElementChild.classList.toggle('spin',busy)
}
function beep(){
 if(!sound||!ctx)return
 const o=ctx.createOscillator(),gain=ctx.createGain(),t=ctx.currentTime
 o.connect(gain).connect(ctx.destination);o.frequency.value=740
 gain.gain.setValueAtTime(.08,t);gain.gain.exponentialRampToValueAtTime(.001,t+.3)
 o.start();o.stop(t+.32)
}
async function scan(){
 if(busy)return
 const started=Date.now();busy=true;if(!current.length)labels()
 const gen=generation,role=$('role').value
 if(!current.length)render()
 try{
  const res=await fetch('/scan',{method:'POST',headers:{'Content-Type':'application/json','X-Scan':'1'},body:JSON.stringify({direct:true,stream:true,venue:$('venue').value,game:$('game').value,mode:'',role,budget:prefs.bank,limit:prefs.limit,threshold:prefs.threshold}),signal:AbortSignal.timeout(45000)})
  const data=await res.json()
  if(gen!==generation)return
  if(!res.ok||data.error)throw Error(data.error||'Источник недоступен')
  const at=Date.now(),result=[]
  for(const m of data.items){
   if(m.error)continue
   m.values.forEach((x,i)=>{
    if(!x)return
    const venue=m.venue||$('venue').value,key=[venue,m.id,i,role].join('-')
    result.push({key,venue,transport:m.transport,stamp:m.stamp,duelPath:m.duelPath,x,at,role,limit:prefs.limit,code:m.game||m.slug.split('-')[0],market:m.market,slug:m.slug,title:m.title,format:m.market||m.title.match(/BO\d+/i)?.[0]||'Серия',pm:m.teams[i],du:m.teams[1-i],odds:m.odds[1-i],live:m.live,start:m.start*1000,until:Math.min(x.bookTime*1000+(x.sourceTime?10000:20000),m.stamp*1000+(m.live?5000:12000),m.live?Infinity:m.start*1000)})
   })
  }
  const old=new Map(current.map(r=>[r.key,r]))
  for(const r of result){
   const prior=old.get(r.key)
   if(!r.x.since&&prior?.x.since){r.x.state='gone';r.ended=at}
   else if(!r.x.since&&prior?.ended>at-6000){r.x.state='gone';r.ended=prior.ended}
  }
  current=result.sort((a,b)=>b.x.roi-a.x.roi)
  const fresh=new Set(current.filter(r=>!stale(r)&&signal(r)).map(r=>r.key))
  const changed=[...fresh].some(k=>!previous.has(k))
  if(changed&&current.some(r=>inStage(r)&&fresh.has(r.key)&&!previous.has(r.key)))beep()
  previous=fresh
  if(current.length&&(changed||at-lastArchive>=15000)){
   archive=[...current.map(r=>({...r,archived:true,key:r.key+'-'+at})),...archive].slice(0,120)
   save('history',archive);lastArchive=at
  }
  last=data;failed=false
  $('notice').textContent=data.note||''
  $('time').textContent=(data.venues?Object.values(data.venues).map(d=>d.ws?'WS':'HTTP').join(' / '):data.ws?'WS':'HTTP')+' · '+time(data.generated*1000,true)
 }catch(e){
  if(gen===generation){failed=true;current=[];last=null;$('notice').textContent=e.message.includes('JSON')?'Сервис временно недоступен. Повторите поиск.':e.message}
 }finally{
  busy=false;next=started+Number($('interval').value)*1000;labels();render()
  if(gen!==generation)scan()
 }
}
document.addEventListener('click',e=>{
 const el=e.target.closest('button')
 if(!el)return
 const d=el.dataset
 if(d.journal!=null){
  const r=$('detail').open?journalQuote:visible.find(v=>v.key===selected)
  if(!r)return
  const x=r.x
  const draft={match:rowName(r),market:r.market||'Победитель серии',mode:r.live?'live':'pre',
   a:venueName(r.venue),b:'Duel',sa:Math.round((x.pm+x.fee)*100),sb:Math.round(x.duel*100),
   oa:Math.round(x.shares/(x.pm+x.fee)*1e6),ob:Math.round(r.odds*1e6),
   memo:role(r)+' · '+r.pm+' / '+r.du+' · комиссия '+cash(x.fee)+' включена'}
  sessionStorage.setItem(prefix+'edge-draft',JSON.stringify(draft))
  location.href='/journal?new'
  return
 }
 if(d.editTotal!=null){
  if(!$('detail').open){
   const r=visible.find(v=>v.key===selected)
   if(!r)return
   openCalculation(r)
  }
  $('forkAmount')?.focus()
  $('forkAmount')?.select()
  return
 }
 if(d.queue!=null&&dialogRow&&bookSide==='maker'){
  const field=$('forkAmount')
  if(!byShares)savedBudget=field.value
  byShares=true
  field.value=fmt(+d.queue)
  updateDetail(dialogRow)
  return
 }
 if(d.price!=null||d.priceMode){
  if(!dialogRow)return
  if(d.price!=null){
   const unset=bookSide===d.side&&bookPrice===+d.price
   bookPrice=unset?null:+d.price
   bookSide=unset?null:d.side
  }
  if(d.priceMode==='auto'){bookPrice=null;bookSide=null}
  if(bookSide!=='maker')restoreBudget()
  through=bookSide==='taker'&&(d.priceMode?d.priceMode==='through':through)
  updateDetail(dialogRow)
  return
 }
 if(d.tab){
  tab=d.tab;selected='';sort=tab==='history'?'time':'roi';dir=-1;render()
 }else if(d.mode){mode=d.mode;save('matchStage',mode);render()}
 else if(d.open){for(const k in prefs)$(k).value=prefs[k];openDialog('settings')}
 else if(el.classList.contains('close'))el.closest('dialog').close()
 else if(d.index!=null||d.expand!=null){
  const r=d.index!=null?visible[+d.index]:visible.find(v=>v.key===selected)
  if(!r)return
  selected=r.key;render()
  if(d.expand!=null||innerWidth<=1010)openCalculation(r)
 }else if(el.id==='more'){
  if(tab==='history'){
   if(confirm('Удалить историю расчётов на этом устройстве?')){archive=[];save('history',archive);render()}
   return
  }
  openDialog('info','<div class="flex between"><h2>Детали поиска</h2><button class="close">'+icon('x')+'</button></div>'+
  (last?(last.venues?Object.entries(last.venues).map(([v,d])=>stat(venueName(v)+' × Duel · совпало',d.found+' / '+d.pm)).join(''):stat(venueName($('venue').value),last.pm)+stat('Duel.com',last.duel))+stat('Совпадений',last.found)+stat('Проверено',last.checked)+
  Object.entries(last.venues||{[$('venue').value]:last}).map(([v,d])=>
  '<p><b>'+venueName(v)+'</b> · рынков '+d.pm+' · Duel в этих играх '+d.duel+'</p>'+
  (d.samples||[]).map(([label,teams])=>teams.length?'<p>'+esc(label)+' · '+esc(teams.join(' / '))+'</p>':'').join('')).join('')+
  '<p>'+esc(last.leagues.join(' · '))+'</p>'+last.items.map(m=>'<p>'+esc(m.title)+(m.error?'<br>'+esc(m.error):'')+'</p>'+matchLinks({...m,venue:m.venue||$('venue').value})).join(''):'<p>Пока нет данных.</p>')+
  '<p>Подтверждение требует новой линии Duel и повторной проверки цены и объёма в стакане. Время рядом со статусом показывает, сколько держится доходность выше порога. Для мейкера исполнение не гарантировано.</p><p>В каждой строке первая команда относится к '+($('venue').value==='both'?'указанной площадке':venueName($('venue').value))+', вторая к Duel. Для одного матча возможны два направления. Звёздочка означает, что срок действия цены истёк.</p><a href="/edge/classic.html">Ручной расчёт, диагностика и DuelAPI ↗</a>')
 }
})
$('prefs').onsubmit=e=>{
 e.preventDefault()
 for(const k in prefs)prefs[k]=$(k).value===''?'':Number($(k).value)
 save('prefs',prefs);setLabels();$('settings').close();reset()
}
$('sound').onclick=async()=>{
 try{
  ctx??=new AudioContext();await ctx.resume()
  sound=!sound;beep()
  $('sound').innerHTML=icon(sound?'volume-2':'volume-x')
  $('sound').title=sound?'Выключить звук':'Включить звук'
 }catch{$('notice').textContent='Браузер заблокировал звук'}
}
$('query').oninput=render
document.addEventListener('keydown',e=>{if(e.key==='/'&&!document.querySelector('dialog[open]')&&e.target.tagName!=='INPUT'){e.preventDefault();$('query').focus()}})
for(const [id,key] of [['roiSort','roi'],['volSort','available']])$(id).onclick=()=>{dir=sort===key?-dir:-1;sort=key;render()}
$('role').onchange=()=>{save('role',$('role').value);reset()}
$('venue').onchange=()=>{save('venueMode',$('venue').value)
 const url=new URL(location.href)
 if(url.searchParams.has('venue')){
  url.searchParams.delete('venue')
  history.replaceState(null,'',url)
 }
 reset()}
if(account)$('game').value=getSaved('game','all')
$('game').onchange=()=>{if(account)save('game',$('game').value);reset()}
$('refresh').onclick=scan
$('toggle').onclick=()=>{paused=!paused;labels();if(!paused)scan()}
$('interval').onchange=()=>next=Date.now()+Number($('interval').value)*1000
setInterval(()=>{
 if(!busy&&!paused&&Date.now()>=next-30&&!document.hidden)scan()
 if(visible.filter(stale).length!==Number($('rows').dataset.expired)||tab==='alerts'&&visible.some(stale)||$('badge').textContent.startsWith('Сигналы')&&$('badge').textContent!=='Сигналы · '+signalCount())render()
 if(paused||Number($('interval').value)>1)render()
 for(const el of document.querySelectorAll('[data-book-age]')){
  const row=visible[+el.dataset.bookAge]
  if(row)el.textContent=bookAge(row)
 }
 for(const el of document.querySelectorAll('.age'))if(Date.now()>=+el.dataset.until)el.textContent=el.textContent.replace('Снимок','Архивная цена')
},1000)
scan()
