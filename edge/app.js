const $=id=>document.getElementById(id)
const icon=k=>'<svg class="icon" aria-hidden="true"><use href="#i-'+k+'"/></svg>'
document.querySelectorAll('i').forEach(el=>el.outerHTML=icon(el.textContent))
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const fmt=n=>n.toFixed(2),cash=n=>'$'+fmt(n),pct=n=>(n>0?'+':'')+fmt(n)+'%',cent=n=>Number((n*100).toFixed(2))+' ¢'
const time=(t,sec=false)=>new Date(t).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit',second:sec?'2-digit':undefined,timeZone:'Europe/Moscow'})
const date=t=>new Date(t).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit'})
const codes={cs2:'CS2',val:'Valorant',dota2:'Dota 2',lol:'LoL',rl:'Rocket League',codmw:'Call of Duty'}
const paths={val:'M2 5l11 14H8L2 12ZM22 5v7l-4 5h-5Z',dota2:'M2 2L22 22H2ZM9 2H22V15Z',lol:'M5 2H13L11 5V17H20L18 22H5L7 19V5Z',cs2:'M1 4H12V8H5V16H12V20H1ZM14 4H23V13H18V16H23V20H14V10H19V8H14Z'}
function game(k){
 const c=({val:'#ff5368',dota2:'#ff795a',cs2:'#f2ab43',lol:'#56cfff'})[k]||'#afa1ff'
 return '<span class="game" style="color:'+c+';background:'+c+'19">'+(paths[k]?'<svg width="20" height="20" viewBox="0 0 24 24"><path d="'+paths[k]+'" fill="currentColor"/></svg>':esc(k.toUpperCase().slice(0,3)))+'</span>'
}
const names={scan:'Сканер вилок',history:'История',alerts:'Сигналы'}
const getSaved=(k,d)=>{try{return JSON.parse(localStorage.getItem('edge-'+k))??d}catch{return d}}
function save(k,v){try{localStorage.setItem('edge-'+k,JSON.stringify(v))}catch{$('notice').textContent='Браузер не смог сохранить историю.'}}
let prefs=getSaved('prefs',{bank:100,threshold:0,minSize:0,limit:''})
let archive=getSaved('history',[]),current=[],visible=[],last=null,selected='',tab='scan',mode='all',sort='roi',dir=-1
let paused=false,busy=false,next=0,generation=0,previous=new Set(),sound=false,ctx,failed=false
$('venue').value=getSaved('venue','poly')==='predict'?'predict':'poly'
const venueName=v=>v==='predict'?'Predict.fun':'Polymarket'
function matchLinks(r){
 const base=r.venue==='predict'?'https://predict.fun/market/':'https://polymarket.com/event/'
 const link=(url,label)=>'<a target="_blank" rel="noopener noreferrer" href="'+esc(url)+'">'+label+' ↗</a>'
 const duel=/^[/][a-zA-Z0-9_/-]+-\d+$/.test(r.duelPath)?link('https://duel.com/sports?bt-path='+r.duelPath,'Duel.com'):'<small>Нет ссылки Duel</small>'
 return '<div class="matchLinks flex">'+link(base+encodeURIComponent(r.slug),venueName(r.venue))+duel+'</div>'
}
$('role').value=getSaved('role','taker')
function setLabels(){
 $('bankBtn').textContent='Бюджет $'+prefs.bank
 $('thresholdBtn').textContent='Порог '+prefs.threshold+'%'
}
setLabels()
const stale=r=>Date.now()>=r.until
const confirmed=r=>r.x.state==='confirmed'&&Date.now()<r.x.verifiedUntil*1000&&!stale(r)
const signal=r=>(confirmed(r)||r.x.state==='maker')&&r.x.profit>0&&r.x.roi+1e-9>=prefs.threshold&&r.x.total+1e-8>=prefs.minSize
const role=r=>r.x.role==='maker'?'Мейкер':'Тейкер'
const rowName=r=>r.pm+' · '+r.du
const stat=(a,b)=>'<div class="flex between stat"><small>'+esc(a)+'</small><b>'+esc(b)+'</b></div>'
function chart(r){
 const bids=r.x.role==='maker',levels=bids?r.x.bids:r.x.asks
 if(!levels?.length)return ''
 let sum=0
 const cum=levels.map(a=>sum+=a[1])
 const points=cum.map((v,j)=>[Math.round(4+311*(j+1)/levels.length),Math.round(81-74*v/sum)])
 const d='M4 81 '+points.map(([x,y])=>'H'+x+'V'+y).join(' ')
 return '<div class="flex between axis"><small>Глубина '+(bids?'покупок':'продаж')+'</small><small>'+Math.round(sum).toLocaleString('ru')+' долей</small></div>'+
 '<svg class="chart" viewBox="0 0 320 88" preserveAspectRatio="none"><defs><linearGradient id="depth'+r.at+'" x2="0" y2="1"><stop stop-color="#49e4b7" stop-opacity=".28"/><stop offset="1" stop-color="#49e4b7" stop-opacity="0"/></linearGradient></defs><path d="M0 20H320M0 41H320M0 62H320" stroke="#30414b" stroke-dasharray="4 4"/><path d="'+d+' V88H4Z" fill="url(#depth'+r.at+')"/><path d="'+d+'" stroke="#49e4b7" fill="none" stroke-width="2.3"/><circle cx="315" cy="7" r="4" fill="#49e4b7"/></svg>'+
 '<div class="flex between axis"><small>'+cent(levels[0][0])+'</small><small>Накопленный объём</small><small>'+cent(levels.at(-1)[0])+'</small></div>'
}
function leg(name,team,price,cost){
 return '<div class="flex between stat"><div class="flex leg"><span class="logo '+(name==='Duel'?'duel':'')+'">'+name[0]+'</span><div class="leg"><b>'+name+'</b><small>'+esc(team)+' · '+price+'</small></div></div><b>'+cash(cost)+'</b></div>'
}
const seconds=t=>Math.max(0,Math.floor(t/1000))+' с'
function stateLabel(r){
 if(r.archived)return 'Архив'
 if(stale(r))return 'Устарела'
 if(r.x.role==='maker')return 'Мейкер'
 if(r.x.state==='gone')return 'Исчезла'
 if(!r.x.since)return ''
 return (confirmed(r)?'Подтверждена':'Проверяется')+' · '+seconds(Date.now()-r.x.since*1000)
}
function freshness(r){
 if(!r.stamp)return ''
 const now=r.archived?r.at:Date.now()
 const age=t=>seconds(now-t*1000)
 return '<div class="freshness"><span class="'+(confirmed(r)&&!r.archived?'green':'')+'">'+stateLabel(r)+'</span><span>'+venueName(r.venue)+' '+(r.transport||'')+' '+age(r.x.bookTime)+' · Duel '+age(r.stamp)+'</span></div>'
}
let dialogKey='',lastArchive=0
function detail(r,expanded=false){
 const x=r.x,maker=x.role==='maker',color=x.roi>0?'green':'red'
 const levels=(maker?x.bids:x.asks)||[],max=Math.max(...levels.map(a=>a[1]),1)
 const warning=maker?'При полном исполнении заявки. Цена на Duel может измениться.':'Объём ограничен стаканом. Сверьте правила расчёта на обеих площадках.'
 return '<div class="flex between"><span class="tiny">Расчёт · '+role(r)+(r.role==='improve'?' +1 шаг':'')+'</span><button class="'+(expanded?'close':'plain')+'" '+(expanded?'':'data-expand')+' title="'+(expanded?'Закрыть':'Развернуть')+'">'+icon(expanded?'x':'expand')+'</button></div>'+
 '<div class="summary"><div class="hero"><h3>'+esc(rowName(r))+'</h3><p>'+esc(codes[r.code]||r.code)+'　/　'+esc(r.format)+'　/　'+(r.live?'Лайв':date(r.start)+' в '+time(r.start)+' МСК')+'</p></div>'+
 '<div class="flex between '+color+'"><div class="big">'+pct(x.roi)+'</div><div class="profit">'+(x.profit>0?'+':'−')+cash(Math.abs(x.profit))+'</div></div>'+
 '<p class="hint age warning" data-until="'+r.until+'">'+(stale(r)?'Архивная цена · ':'Снимок · ')+date(r.at)+' '+time(r.at,true)+' МСК</p><hr>'+
 freshness(r)+matchLinks(r)+chart(r)+'<hr>'+leg(venueName(r.venue),r.pm,cent(x.avg),x.pm+x.fee)+leg('Duel',r.du,'×'+fmt(r.odds),x.duel)+
 '<div class="bar" style="--part:'+100*(x.pm+x.fee)/x.total+'%"></div>'+stat('Всего',cash(x.total))+stat('Объём покупки',fmt(x.shares)+' долей')+stat('Комиссия в сумме покупки',cash(x.fee))+
 (maker?stat('Уже заявлено по цене',fmt(x.queued)+' долей'):stat('Проскальзывание',cent(x.slippage)))+
 '<p class="hint">'+warning+'</p></div>'+
 (expanded?'<div class="params"><hr><h2>Параметры заявки</h2>'+stat('Площадка Duel · лимит',r.limit?cash(+r.limit):'Неизвестен')+
 (maker?stat('Лучшая покупка / продажа',cent(x.bid)+' / '+cent(x.bestAsk))+stat('Тейкер на том же снимке',x.takerRoi==null?'Нет объёма':pct(x.takerRoi)+' на '+cash(x.takerTotal)):stat('Лучшая / последняя цена',cent(x.bestAsk)+' / '+cent(x.worstAsk))+stat('Объём при пороге '+x.threshold+'%',cash(x.capacity))+stat('При расходе '+cash(x.fullTotal),pct(x.fullRoi)))+
 '<hr><h2>Стакан · '+(maker?'покупки':'продажи')+'</h2><p>Цена и количество долей · до 8 лучших уровней</p>'+
 levels.slice(0,8).map(([v,n])=>'<div class="depth flex between" style="--n:'+n/max*100+'%">'+cent(v)+'<b>'+fmt(n)+'</b></div>').join('')+
 '<p>'+esc(r.title)+'</p></div>':
 '<button class="primary wide" data-expand>'+icon('calculator')+'Открыть расчёт</button>')
}
function render(){
 const venue=$('venue').value
 $('rows').dataset.venue=venue
 $('venueColumn').textContent=$('venueFooter').textContent=venueName(venue)
 const query=$('query').value.toLowerCase().trim()
 const list=(tab==='history'?archive:current).filter(r=>(r.venue||'poly')===venue&&(tab!=='alerts'||signal(r)&&!stale(r))&&($('game').value==='all'||r.code===$('game').value)&&r.title.toLowerCase().includes(query))
 visible=list.filter(r=>mode==='all'||(mode==='live')===r.live)
 if(sort!=='time')visible.sort((a,b)=>dir*(a.x[sort]-b.x[sort]))
 const n= current.filter(r=>signal(r)&&!stale(r)).length
 $('badge').textContent=tab==='history'?list.length+' записей':'Сигналы · '+n
 $('heading').textContent=names[tab]
 $('line').textContent=tab==='scan'?'Линия матчей':tab==='history'?'Последние расчёты':'По заданному порогу'
 $('when').textContent=tab==='history'?'Снимок':'Старт'
 $('counts').textContent=tab==='history'?'До 120 записей в этом браузере':last?'Совпадений '+last.found+' · Проверено '+last.checked:'Поиск по двум площадкам'
 $('more').textContent=tab==='history'?'Очистить':'Детали поиска'
 for(const el of document.querySelectorAll('[data-tab]'))el.classList.toggle('chosen',el.dataset.tab===tab)
 for(const el of document.querySelectorAll('[data-mode]')){
  let key=el.dataset.mode
  el.classList.toggle('chosen',key===mode)
  el.textContent=({all:'Все',live:'Лайв',pre:'Прематч'})[key]+'  '+list.filter(r=>key==='all'||(key==='live')===r.live).length
 }
 $('roiSort').textContent='ROI'+(sort==='roi'?dir<0?' ↓':' ↑':'')
 $('volSort').textContent='Объём'+(sort==='total'?dir<0?' ↓':' ↑':'')
 if(!visible.some(r=>r.key===selected))selected=visible[0]?.key
 const active=visible.find(r=>r.key===selected)
 $('rows').innerHTML=visible.map((r,j)=>{
  let old=stale(r),t=tab==='history'?time(r.at,true):r.live?'LIVE':time(r.start)
  return '<button class="tr '+(r.key===selected?'active':'')+'" data-index="'+j+'" title="'+esc(r.title)+'"><span class="team flex">'+game(r.code)+'<div><b>'+esc(rowName(r))+'</b><small>'+t+(tab==='history'?' · '+date(r.at):r.live?'':' · '+date(r.start))+' · '+role(r)+'</small><small class="life '+(confirmed(r)?'green':'')+'">'+stateLabel(r)+'</small></div></span><span class="'+(t==='LIVE'?'live':'muted')+'">'+(t==='LIVE'?'● ':'')+t+(tab==='history'?'<small class="subdate">'+date(r.at)+' · '+role(r)+'</small>':r.live?'':'<small class="subdate">'+date(r.start)+'</small>')+'</span><span>'+fmt(r.x.shares/(r.x.pm+r.x.fee))+'</span><span>'+fmt(r.odds)+'</span><span>'+cash(r.x.total)+'</span><strong class="'+(old?'old':r.x.roi>0?'green':'red')+'">'+pct(r.x.roi)+(old?' *':'')+'</strong>'+icon('chevron-right')+'</button>'
 }).join('')||'<div class="empty">'+(busy?'Сверяем матчи и цены…':tab==='history'?'История пока пуста':tab==='alerts'?'Свежих сигналов по порогу нет':'Нет подходящих расчётов. Проверьте фильтры и детали поиска.')+'</div>'
 $('side').innerHTML=active?detail(active):'<div class="empty">'+icon('calculator')+'<p>Выберите матч для расчёта</p></div>'
 if($('detail').open&&dialogKey&&tab!=='history'){
  const updated=current.find(r=>r.key===dialogKey)
  const scroll=$('detail').scrollTop
  $('detail').innerHTML=updated?detail(updated,true):'<button class="close">'+icon('x')+'</button><p>Котировка больше недоступна.</p>'
  $('detail').scrollTop=scroll
 }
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
    const venue=$('venue').value,key=[venue,m.id,i,role].join('-')
    result.push({key,venue,transport:m.transport,stamp:m.stamp,duelPath:m.duelPath,x,at,role,limit:prefs.limit,code:m.slug.split('-')[0],slug:m.slug,title:m.title,format:m.title.match(/BO\d+/i)?.[0]||'Серия',pm:m.teams[i],du:m.teams[1-i],odds:m.odds[1-i],live:m.live,start:m.start*1000,until:Math.min(x.bookTime*1000+20000,m.stamp*1000+(m.live?5000:12000),m.live?Infinity:m.start*1000)})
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
  if(changed)beep()
  previous=fresh
  if(current.length&&(changed||at-lastArchive>=15000)){
   archive=[...current.map(r=>({...r,archived:true,key:r.key+'-'+at})),...archive].slice(0,120)
   save('history',archive);lastArchive=at
  }
  last=data;failed=false
  $('notice').textContent=data.note||''
  $('time').textContent=(data.ws?'WS':'HTTP')+' · '+time(data.generated*1000,true)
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
 if(d.tab){
  tab=d.tab;selected='';mode='all';sort=tab==='history'?'time':'roi';dir=-1;render()
 }else if(d.mode){mode=d.mode;render()}
 else if(d.open){for(const k in prefs)$(k).value=prefs[k];openDialog('settings')}
 else if(el.classList.contains('close'))el.closest('dialog').close()
 else if(d.index!=null||d.expand!=null){
  const r=d.index!=null?visible[+d.index]:visible.find(v=>v.key===selected)
  if(!r)return
  selected=r.key;render()
  if(d.expand!=null||innerWidth<=1010){dialogKey=r.key;openDialog('detail',detail(r,true))}
 }else if(el.id==='more'){
  if(tab==='history'){
   if(confirm('Удалить историю расчётов на этом устройстве?')){archive=[];save('history',archive);render()}
   return
  }
  openDialog('info','<div class="flex between"><h2>Детали поиска</h2><button class="close">'+icon('x')+'</button></div>'+
  (last?stat(venueName($('venue').value),last.pm)+stat('Duel.com',last.duel)+stat('Совпало матчей',last.found)+stat('Проверено',last.checked)+
  '<p>'+esc(last.leagues.join(' · '))+'</p>'+last.items.map(m=>'<p>'+esc(m.title)+(m.error?'<br>'+esc(m.error):'')+'</p>'+matchLinks({...m,venue:$('venue').value})).join(''):'<p>Пока нет данных.</p>')+
  '<p>Подтверждение требует новой линии Duel и повторной проверки цены и объёма в стакане. Время рядом со статусом показывает, сколько держится доходность выше порога. Для мейкера исполнение не гарантировано.</p><p>В каждой строке первая команда относится к '+venueName($('venue').value)+', вторая к Duel. Для одного матча возможны два направления. Звёздочка означает, что срок действия цены истёк.</p><a href="/edge/classic.html">Ручной расчёт, диагностика и DuelAPI ↗</a>')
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
for(const [id,key] of [['roiSort','roi'],['volSort','total']])$(id).onclick=()=>{dir=sort===key?-dir:-1;sort=key;render()}
$('role').onchange=()=>{save('role',$('role').value);reset()}
$('venue').onchange=()=>{save('venue',$('venue').value);reset()}
$('game').onchange=reset
$('refresh').onclick=scan
$('toggle').onclick=()=>{paused=!paused;labels();if(!paused)scan()}
$('interval').onchange=()=>next=Date.now()+Number($('interval').value)*1000
setInterval(()=>{
 if(!busy&&!paused&&Date.now()>=next-30&&!document.hidden)scan()
 if(visible.filter(stale).length!==Number($('rows').dataset.expired)||tab==='alerts'&&visible.some(stale)||$('badge').textContent.startsWith('Сигналы')&&$('badge').textContent!=='Сигналы · '+current.filter(r=>signal(r)&&!stale(r)).length)render()
 if(paused||Number($('interval').value)>1)render()
 for(const el of document.querySelectorAll('.age'))if(Date.now()>=+el.dataset.until)el.textContent=el.textContent.replace('Снимок','Архивная цена')
},1000)
scan()
