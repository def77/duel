'use strict'
const $=id=>document.getElementById(id)
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const today=()=>new Date(Date.now()+10800000).toISOString().slice(0,16)
const date=d=>new Date(d+'T00:00:00Z')
const add=(d,n)=>new Date(+date(d)+n*86400000).toISOString().slice(0,10)
const title=(d,day=true)=>date(day?d:d+'-01').toLocaleDateString('ru',{day:day?'numeric':undefined,month:'long',year:'numeric',timeZone:'UTC'}).replace(' г.','')
const fmt=(n,d=2)=>n.toLocaleString('ru',{minimumFractionDigits:d,maximumFractionDigits:d})
const sign=n=>n>0?'+':''
const cls=n=>n>0?'pos':n<0?'neg':''
let rows=[],visible=[],editing=null,layout=localStorage.getItem('journal-view')||'night'
let month='',picked='',rub=false,rate=Number(localStorage.getItem('journal-fx'))||0,busy=false
const money=(n,signed=false)=> (signed?sign(n):'')+fmt(n*(rub?rate:1)/100)
const unit=()=>rub?'RUB':'USDT'
const colors=new Map(Object.entries({Polymarket:'#4876ed','Predict.fun':'#9764ec',Duel:'#f07152',BetBoom:'#cf405b'}))
const color=name=>colors.get(name)||'#488899'
const logo=name=>'<span class="logo" style="background:'+color(name)+'">'+esc(name[0].toUpperCase())+'</span>'
const closed=r=>['a','b','manual'].includes(r.status)
function gain(r,k){
 if(!closed(r))return 0
 const stake=r['s'+k]
 const payout=r.status==='manual'?r['p'+k]:r.status===k?Math.round(stake*r['o'+k]/1e6):0
 return payout-stake
}
const profit=r=>gain(r,'a')+gain(r,'b')
const stake=r=>r.sa+r.sb
const roi=(p,s)=>s?fmt(100*p/s)+'%':'—'
const sum=(list,fn)=>list.reduce((v,r)=>v+fn(r),0)
function stats(list){
 const done=list.filter(closed),p=sum(done,profit),s=sum(done,stake)
 return {p,s,n:done.length,roi:roi(p,s)}
}
const options=(r,val)=>Object.entries({open:'Открыта',a:r.a||'Площадка 1',b:r.b||'Площадка 2',void:'Возврат',manual:'Вручную'}).map(([v,t])=>'<option value="'+v+'" '+(v===val?'selected':'')+'>'+esc(t)+'</option>').join('')
function period(n){
 const d=today().slice(0,10)
 $('from').value=add(d,n<0?-1:1-n)
 $('to').value=add(d,n<0?-1:0)
 document.querySelectorAll('[data-days]').forEach(b=>b.classList.toggle('on',+b.dataset.days===n))
 month=$('to').value.slice(0,7);picked=''
}
function groups(list,len){
 const map=new Map()
 for(const r of list){
  const k=r.when.slice(0,len)
  if(!map.has(k))map.set(k,[])
  map.get(k).push(r)
 }
 return map
}
function graph(days){
 const w=620,h=178,x=68,y=12,b=149
 let running=0
 const seq=days.map(([d,p])=>[d,layout==='night'?(running+=p):p])
 if(!seq.length)return '<div class="empty">Нет рассчитанных вилок за период</div>'
 if(layout==='night')seq.unshift(['',0])
 const hi=Math.max(1,...seq.map(v=>v[1])),lo=Math.min(0,...seq.map(v=>v[1]))
 const Y=p=>y+(hi-p)/(hi-lo)*(b-y),step=(w-x-14)/(seq.length-(layout==='night'?1:0))
 const X=i=>x+step*(i+(layout==='night'?0:.5))
 const path=seq.map(([,p],i)=>(i?'L':'M')+X(i)+' '+Y(p)).join(' ')
 let svg='<svg class="graph" viewBox="0 0 '+w+' '+h+'" preserveAspectRatio="none"><defs><linearGradient id="fill" x2="0" y2="1"><stop stop-color="var(--green)" stop-opacity=".32"/><stop offset="1" stop-color="var(--green)" stop-opacity="0"/></linearGradient></defs>'
 for(let i=0;i<5;i++){
  const p=lo+(hi-lo)*i/4
  svg+='<path d="M'+x+' '+Y(p)+'H620" stroke="var(--line)" stroke-dasharray="4 4"/><text x="58" y="'+(Y(p)+4)+'" text-anchor="end" fill="var(--muted)" font-size="11">'+fmt(p*(rub?rate:1)/100,Math.abs(hi-lo)<500?2:0)+'</text>'
 }
 if(layout==='night')svg+='<path d="'+path+'V'+b+'H'+x+'Z" fill="url(#fill)"/><path d="'+path+'" stroke="var(--green)" stroke-width="2.6" fill="none" stroke-linejoin="round"/>'
 else svg+='<path d="M'+x+' '+Y(0)+'H620" stroke="var(--muted)"/>'
 seq.forEach(([d,p],i)=>{
  if(!d)return
  const label='<title>'+title(d)+' · '+money(p,true)+' '+unit()+'</title>'
  const width=Math.min(25,step*.64)
  svg+=layout==='night'?'<circle cx="'+X(i)+'" cy="'+Y(p)+'" r="'+(i===seq.length-1?4:2.6)+'" fill="var(--green)">'+label+'</circle>':'<rect x="'+(X(i)-width/2)+'" y="'+Math.min(Y(p),Y(0))+'" width="'+width+'" height="'+Math.abs(Y(p)-Y(0))+'" rx="3" fill="var(--'+(p<0?'red':'green')+')">'+label+'</rect>'
  if((seq.length-1-i)%Math.ceil(seq.length/7)===0)svg+='<text x="'+X(i)+'" y="171" text-anchor="middle" fill="var(--muted)" font-size="11">'+d.slice(8)+'.'+d.slice(5,7)+'</text>'
 })
 return svg+'</svg>'
}
function breakdown(list,total){
 const places=new Map()
 for(const r of list.filter(closed))for(const k of ['a','b']){
  const name=r[k],v=places.get(name)||{s:0,p:0}
  v.s+=r['s'+k];v.p+=gain(r,k);places.set(name,v)
 }
 let start=0,stops=[],bars=''
 const max=Math.max(1,...[...places.values()].map(v=>Math.abs(v.p)))
 for(const [name,v] of [...places].sort((a,b)=>b[1].p-a[1].p)){
  const end=start+100*v.s/total
  stops.push(color(name)+' '+start+'% '+end+'%');start=end
  bars+='<div class="platform"><div class="flex">'+logo(name)+esc(name)+'<strong class="push '+cls(v.p)+'">'+money(v.p,true)+'</strong><small>'+roi(v.p,v.s)+'</small></div><div class="track"><div style="background:'+color(name)+';width:'+Math.abs(v.p)*100/max+'%"></div></div></div>'
 }
 return '<section class="card plot"><h2>По площадкам</h2><span class="sub">Прибыль и ROI · доля в обороте</span><div class="breakdown"><div class="bars">'+(bars||'<div class="empty">Пока нет выплат</div>')+'</div>'+(total?'<div class="ring" style="background:conic-gradient('+stops.join(',')+')"><div><small>Оборот</small><b>'+Intl.NumberFormat('ru',{notation:'compact',maximumFractionDigits:1}).format(total*(rub?rate:1)/100)+'</b></div></div>':'')+'</div></section>'
}
function calendar(days){
 const map=new Map(days),first=month+'-01'
 let html='<section class="card calendar"><div class="flex"><h2>'+title(month,false)+'</h2><button class="push" data-shift="-1" aria-label="Предыдущий месяц">‹</button><button data-shift="1" aria-label="Следующий месяц">›</button></div><div class="grid">'
 html+=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map(d=>'<small>'+d+'</small>').join('')+'<i></i>'.repeat((date(first).getUTCDay()+6)%7)
 for(let d=first;d.startsWith(month);d=add(d,1)){
  const p=map.get(d)
  const amount=p==null?'':money(p,true)
  const out=d<$('from').value||d>$('to').value
  html+='<button '+(out?'disabled':'')+' data-date="'+d+'" title="'+amount+'" class="'+(picked===d?'picked ':'')+(p>0?'gain':p<0?'loss':'')+'">'+Number(d.slice(8))+'<b class="'+cls(p)+'">'+amount+'</b></button>'
 }
 return html+'</div></section>'
}
function render(){
 document.body.className=layout
 document.querySelectorAll('[data-layout]').forEach(b=>b.classList.toggle('on',b.dataset.layout===layout))
 $('usd').classList.toggle('on',!rub);$('rub').classList.toggle('on',rub)
 $('fx').hidden=!rub;$('fx').textContent='Курс '+rate
 const search=$('search').value.toLowerCase(),filter=$('status').value,place=$('place').value
 visible=rows.filter(r=>r.when.slice(0,10)>=$('from').value&&r.when.slice(0,10)<=$('to').value&&r.match.toLowerCase().includes(search)&&(!place||[r.a,r.b].includes(place))&&(!filter||(filter==='closed'?closed(r):r.status===filter)))
 const s=stats(visible),open=visible.filter(r=>r.status==='open')
 const days=[...groups(visible.filter(closed),10)].reverse().map(([d,list])=>[d,stats(list).p])
 const kpi=(title,val,sub,c='')=>'<section class="card kpi"><span>'+title+'</span><strong class="'+c+'">'+val+'</strong><small>'+sub+'</small></section>'
 const metrics='<div class="kpis">'+kpi('Чистая прибыль · '+unit(),money(s.p,true),days.filter(d=>d[1]>0).length+' дн. в плюсе · '+days.filter(d=>d[1]<0).length+' в минусе',cls(s.p))+kpi('Доходность',s.roi,'ROI за период',cls(s.p))+kpi('Оборот · '+unit(),money(s.s),'Рассчитано вилок · '+s.n)+kpi('В работе · '+unit(),money(sum(open,stake)),'Открыто вилок · '+open.length)+'</div>'
 const bars=breakdown(visible,s.s)
 $('report').innerHTML=layout==='month'?calendar(days)+'<div>'+metrics+bars+'</div>':metrics+'<div class="charts"><section class="card plot"><h2>'+(layout==='night'?'Накопленная прибыль':'Прибыль по дням')+'</h2><span class="sub">Дни с расчётами · '+unit()+'</span>'+graph(days)+'</section>'+bars+'</div>'
 const list=picked?visible.filter(r=>r.when.startsWith(picked)):visible
 $('size').textContent=list.length
 $('list').innerHTML=[...groups(list,+$('group').value)].map(([key,part])=>{
  const t=stats(part)
  return '<details class="group" open><summary>'+(key?title(key,key.length===10):'За период')+'<small>Оборот　'+money(t.s)+' '+unit()+'</small><span class="'+cls(t.p)+'"><small>ROI　'+t.roi+'　　 </small>'+money(t.p,true)+' '+unit()+'</span></summary><table><thead><tr>'+['Время','Матч / рынок','Площадка 1 · ставка','Площадка 2 · ставка','Результат','Прибыль',''].map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+part.map(rowHTML).join('')+'</tbody></table></details>'
 }).join('')||'<div class="card empty">'+(rows.length?'Нет записей по фильтрам':'Добавь первую вилку вручную или из расчёта в сканере.')+'</div>'
 if(picked)$('list').insertAdjacentHTML('afterbegin','<button data-date="'+picked+'">'+title(picked)+'　✕</button>')
}
function rowHTML(r){
 const leg=k=>'<td>'+logo(r[k])+'<span class="legname">'+esc(r[k])+'</span><small>'+money(r['s'+k])+' × '+fmt(r['o'+k]/1e6,3)+'</small></td>'
 return '<tr><td>'+($('group').value==='10'?'':r.when.slice(5,10).split('-').reverse().join('.')+' ')+r.when.slice(11)+'<small>'+(r.mode==='live'?'Лайв':'Прематч')+'</small></td><td><b>'+esc(r.match)+'</b><small>'+esc(r.market)+'</small></td>'+leg('a')+leg('b')+'<td><select aria-label="Результат" data-result="'+r.id+'">'+options(r,r.status)+'</select></td><td class="'+cls(profit(r))+'"><b>'+(r.status==='open'?'—':money(profit(r),true))+'</b></td><td><button data-edit="'+r.id+'">Изменить</button></td></tr>'
}
const field=k=>$('form').elements.namedItem(k)
const keys=['match','market','mode','when','memo','a','b','sa','sb','oa','ob','pa','pb','status']
for(const k of ['a','b']){
 const num=(key,label,min,step)=>'<label>'+label+'<input type="number" step="'+step+'" min="'+min+'" name="'+key+k+'" required></label>'
 $('legs').insertAdjacentHTML('beforeend','<div class="legrow"><label>Площадка '+(k==='a'?1:2)+'<input name="'+k+'" maxlength="64" required list="places"></label>'+num('s','Ставка · USDT',0,.01)+num('o','Коэфф.',1,.000001)+'</div>')
 $('payments').insertAdjacentHTML('beforeend',num('p','Выплата '+(k==='a'?1:2)+' · USDT',0,.01))
}
function scale(k){return ['sa','sb','pa','pb'].includes(k)?100:['oa','ob'].includes(k)?1e6:0}
function read(){
 return Object.fromEntries(keys.map(k=>[k,scale(k)?Math.round(+field(k).value*scale(k)):field(k).value.trim()]))
}
function preview(){
 const r=read()
 $('payments').hidden=r.status!=='manual'
 for(const k of ['pa','pb'])field(k).disabled=$('payments').hidden
 $('total').textContent='Всего '+fmt(stake(r)/100)+' USDT'
 $('net').textContent=r.status==='open'?'Открыта':sign(profit(r))+fmt(profit(r)/100)+' USDT'
 $('net').className=cls(profit(r))
}
function edit(row={}){
 editing=row
 const r={when:today(),a:'Polymarket',b:'Duel',market:'Победитель серии',status:'open',mode:'pre',pa:0,pb:0,...row}
 $('issue').textContent=''
 $('formtitle').textContent=r.id?'Редактирование':'Новая вилка'
 $('delete').hidden=!r.id
 field('status').innerHTML=options(r,r.status)
 for(const k of keys)field(k).value=r[k]==null?'':scale(k)?r[k]/scale(k):r[k]
 preview()
 $('editor').showModal()
}
$('form').oninput=e=>{
 if(['a','b'].includes(e.target.name))field('status').innerHTML=options(read(),field('status').value)
 preview()
}
async function load(change){
 if(busy)return
 busy=true;$('submit').disabled=true
 const msg=$($('editor').open?'issue':'error')
 msg.textContent=''
 try{
  const res=await fetch('/api/journal',change?{method:'POST',headers:{'Content-Type':'application/json','X-Scan':'1'},body:JSON.stringify(change)}:{})
  const data=await res.json()
  if(!res.ok)throw Error(data.error||'Ошибка сервера')
  rows=data.rows.sort((a,b)=>b.when.localeCompare(a.when)||b.id-a.id)
  const place=$('place').value
  $('place').innerHTML='<option value="">Все площадки</option>'+[...new Set(rows.flatMap(r=>[r.a,r.b]))].sort().map(v=>'<option>'+esc(v)+'</option>').join('')
  $('place').value=place
  if(change){
   $('editor').close()
   if(change.action==='save'&&!change.id){
    const d=change.row.when.slice(0,10)
    if(d<$('from').value||d>$('to').value){$('from').value=$('to').value=d;clearPeriod()}
    month=d.slice(0,7);picked=''
    $('place').value=$('search').value=$('status').value=''
   }
  }
  render()
 }catch(err){msg.textContent=err.message;render()}
 finally{busy=false;$('submit').disabled=false}
}
$('form').onsubmit=e=>{
 e.preventDefault()
 const {id,rev}=editing
 load({action:'save',id,rev,row:read()})
}
$('delete').onclick=()=>{
 if(confirm('Удалить запись о матче «'+editing.match+'»?'))load({action:'delete',id:editing.id,rev:editing.rev})
}
$('close').onclick=()=>$('editor').close()
$('new').onclick=()=>edit()
$('list').onchange=e=>{
 const r=rows.find(r=>r.id===+e.target.dataset.result)
 if(!r)return
 const status=e.target.value
 e.target.value=r.status
 const row={...r,status}
 if(status==='manual')edit(row)
 else load({action:'save',id:r.id,rev:r.rev,row})
}
function clearPeriod(){
 document.querySelectorAll('[data-days]').forEach(b=>b.classList.remove('on'))
 picked='';month=$('to').value.slice(0,7)
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button')
 if(!b)return
 const d=b.dataset
 if(d.layout){
  layout=d.layout;localStorage.setItem('journal-view',layout);picked=''
  if(layout==='month'&&$('from').value.slice(0,7)!==month){
   $('from').value=month+'-01'
   clearPeriod()
  }
 }
 else if(d.days)period(+d.days)
 else if(d.edit)return edit(rows.find(r=>r.id===+d.edit))
 else if(d.date)picked=picked===d.date?'':d.date
 else if(d.shift){
  const first=month+'-01'
  month=add(first,+d.shift>0?31:-1).slice(0,7)
  const start=month+'-01'
  $('from').value=start;$('to').value=add(add(start,31).slice(0,7)+'-01',-1)
  clearPeriod()
 }else return
 render()
})
for(const id of ['from','to'])$(id).onchange=()=>{
 if(!$(id).value)$(id).value=today().slice(0,10)
 if($('from').value>$('to').value)$(id==='from'?'to':'from').value=$(id).value
 clearPeriod();render()
}
for(const id of ['place','status','group','search'])$(id).oninput=()=>{picked='';render()}
$('usd').onclick=()=>{rub=false;render()}
$('fx').onclick=$('rub').onclick=()=>{
 const n=Number(prompt('Сколько рублей за 1 USDT? Курс для всех сумм отчёта.',rate||'')?.replace(',','.'))
 if(n>0&&n<1e6){rate=n;rub=true;localStorage.setItem('journal-fx',n);render()}
}
$('share').onclick=async()=>{
 const s=stats(visible)
 const text='Edgeflow · '+$('from').value+' — '+$('to').value+'\nПрибыль '+money(s.p,true)+' '+unit()+' · ROI '+s.roi+' · Оборот '+money(s.s)+' '+unit()+' · Закрыто '+s.n
 try{
  if(navigator.share)await navigator.share({text})
  else{await navigator.clipboard.writeText(text);$('share').textContent='Скопировано';setTimeout(()=>$('share').textContent='↗　Поделиться',2000)}
 }catch(e){if(e.name!=='AbortError')prompt('Скопируй сводку',text)}
}
document.addEventListener('visibilitychange',()=>{
 if(!document.hidden&&!$('editor').open&&!busy)load()
})
period(30)
if(layout==='month'){$('from').value=month+'-01';clearPeriod()}
load().then(()=>{
 if(new URLSearchParams(location.search).has('new')){
  edit(JSON.parse(sessionStorage.getItem('edge-draft')||'{}'))
  sessionStorage.removeItem('edge-draft')
  history.replaceState(null,'','/journal')
 }
})
