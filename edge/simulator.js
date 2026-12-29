'use strict'
const $=id=>document.getElementById(id)
const cash=n=>n==null?'—':'$'+(n/100).toFixed(2)
const signed=n=>n==null?'—':(n<0?'−':n>0?'+':'')+cash(Math.abs(n))
const date=t=>new Date(t*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'})
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c])
let rows=[],filter='all',previous=''
function draw(info,pairs){
 const a=info.start,b=Math.max(a+1,info.last)
 const points=[[a,0]]
 let sum=0
 for(const r of pairs.sort((x,y)=>x.checked-y.checked)){
   sum+=r.profit
   points.push([r.checked,sum])
 }
 points.push([b,sum])
 $('profit').textContent=signed(sum)
 $('profit').style.color=sum<0?'var(--red)':''
 $('from').textContent=date(a)
 $('to').textContent=date(info.last)
 let low=0,high=0
 for(const [,n] of points){low=Math.min(low,n);high=Math.max(high,n)}
 const y=n=>(125-118*(n-low)/Math.max(high-low,1)).toFixed(2)
 const color=sum<0?'var(--red)':'var(--green)'
 let path='M0 '+y(0)
 for(const [t,n] of points)path+=' H'+(800*(t-a)/(b-a)).toFixed(2)+' V'+y(n)
 $('chart').innerHTML=pairs.length?`<svg viewBox="0 0 800 130" preserveAspectRatio="none" role="img" aria-label="Накопленная прибыль пар">
 <defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".35"/><stop offset="1" stop-color="${color}" stop-opacity=".01"/></linearGradient></defs>
 <path d="M0 8H800 M0 47H800 M0 86H800 M0 125H800" stroke="var(--grid,#304050)" stroke-dasharray="4 6"/>
 <path d="${path} V${y(0)} H0 Z" fill="url(#shade)"/><path d="${path}" stroke="${color}" stroke-width="2.5" fill="none" vector-effect="non-scaling-stroke"/></svg>`:'Пока нет пар, прошедших обе проверки'
}
function render(){
 const q=$('search').value.toLowerCase().trim(),venue=$('venue').value
 const list=rows.filter(r=>(!$('tradeSport').value||r.game===$('tradeSport').value)&&(!venue||r.venue===venue)&&[r.title,r.a,r.b].join(' ').toLowerCase().includes(q)
  &&(filter==='all'||(filter==='pair'?r.status==='both':r[filter])))
 $('count').textContent=list.length
 const paired=list.filter(r=>r.status==='both')
 $('tradeStats').textContent='В выборке · пар '+paired.length+' · расчёт пар '+signed(paired.reduce((s,r)=>s+r.profit,0))+' · под риском '+cash(list.reduce((s,r)=>s+r.risk,0))
 const opened=new Set([...document.querySelectorAll('details[open]')].map(e=>e.dataset.id))
 $('list').innerHTML=list.map(r=>{
   const id=r.at+'-'+r.venue+'-'+r.title
   const details=['Старт '+date(r.start)+' МСК','ROI сигнала '+r.roi.toFixed(2)+'%','Лимит '+cash(r.budget*100)]
   if(r.planA!=null)details.push('План '+cash(r.planA)+' + '+cash(r.planB))
   if(r.bought)details.push('Покупка '+date(r.bought),r.shares.toFixed(2)+' долей','Комиссия $'+r.fee.toFixed(4))
   if(r.checked)details.push('Проверка '+date(r.checked))
   if(r.accepted)details.push('Duel принят по модели '+date(r.accepted))
   if(r.slip!=null)details.push('Изменение цены '+r.slip.toFixed(3)+' ¢')
   if(r.final!=null)details.push('Duel при проверке ×'+r.final)
   if(r.release)details.push('Условная разблокировка '+date(r.release))
   if(r.why)details.push(r.why)
   return `<details data-id="${esc(id)}" ${opened.has(id)?'open':''}><summary class="line">
    <span>${date(r.at)}<small>${r.mode}</small></span><b>${esc(r.title)}</b>
    <span>${r.venue} · ${cash(r.exchange)}<small>${esc(r.a)}${r.avg==null?'':' · '+(r.avg*100).toFixed(2)+' ¢'}</small></span>
    <span>${cash(r.duel)}<small>${esc(r.b)} · ${r.duel==null?'сигнал ':''}×${r.duel==null?r.odds:r.final}</small></span>
    <span class="${r.failed||r.profit<0?'bad':r.status==='both'?'ok':''}">${r.label}<small>${r.risk?'Риск '+cash(r.risk):r.status==='both'?(r.active?'В работе':'Разблокировано'):''}</small></span>
    <b class="${r.profit<0?'bad':''}">${signed(r.profit)}<small>Детали ⌄</small></b></summary>
    <div class="more">${esc(details.join(' · '))}</div></details>`
 }).join('')||'<p>Нет записей по выбранным условиям</p>'
}
$('tradeSport').onchange=$('search').oninput=$('venue').onchange=render
$('tabs').onclick=e=>{
 if(!e.target.dataset.f)return
 filter=e.target.dataset.f
 for(const btn of $('tabs').children)btn.classList.toggle('on',btn.dataset.f===filter)
 render()
}
const query=new URLSearchParams(location.search)
const run=['prematch','previous','legacy'].find(key=>query.get(key)==='1')||'current'
const legacy=run==='legacy',archive=run==='previous'
const suffix=run==='current'?'':'?'+run+'=1'
let order='exchange',latest
document.querySelector('[data-run='+run+']').setAttribute('aria-current','page')
$('export').href+=suffix
if(run==='prematch'){
 $('export').download='Edgeflow-prematch.xlsx'
 $('phase').value='0'
 $('phase').disabled=true
 document.querySelector('h1').textContent='Симулятор · только прематч'
}

function show(data){
 const i=data.info
 const models=i.models
 $('life').hidden=!i.lifetimes
 if(i.lifetimes)showLife(i)
 if(models){
   $('models').innerHTML=Object.entries(models).map(([k,v])=>{
    const rate=v.rate==null?'—':v.rate.toFixed(1)+'%'
    const slip=v.slip==null?'—':v.slip.toFixed(3)+' ¢'
    return `<button data-order="${k}" class="${k===order?'on':''}"><b>${k==='duel'?'Duel → Биржа':'Биржа → Duel'}</b> · <span class="${v.profit<0?'bad':''}">${signed(v.profit)}</span>
    <small>Пар ${v.pairs} · ${rate} завершённых попыток · с риском ${v.exposed}</small>
    <small>Риск ${cash(v.risk)} · изменение цены ${slip} · без средств ${v.funds}</small>
    ${v.protected||v.partialHedges?'<small>Защитных выкупов '+v.protected+' · '+signed(v.protectionPnl)+' · частичных '+v.partialHedges+'</small>':''}</button>`
   }).join('')
 }else $('models').innerHTML=''
 rows=data.rows.filter(r=>!models||r.order===order)
 const pairs=rows.filter(r=>r.status==='both')
 draw(i,pairs)
 const metrics=[['Виртуальный банк',cash(i.bank)],['Свободно',cash(models?models[order].free:i.free)],['Прошли обе стороны',pairs.length+' из '+rows.length],['Оборот пар',cash(pairs.reduce((s,r)=>s+r.total,0))],['Под риском',cash(rows.reduce((s,r)=>s+r.risk,0))],['Неудачные попытки',rows.filter(r=>r.failed).length]]
 $('totals').innerHTML=metrics.map(([k,v])=>`<div class="flex"><span>${k}</span><b class="push ${k==='Под риском'?'risk':''}">${v}</b></div>`).join('')
 render()
}
$('models').onclick=e=>{
 const b=e.target.closest('button')
 if(b){order=b.dataset.order;show(latest)}
}
async function refresh(){
 try{
  const res=await fetch('/api/simulator'+(suffix||'?life=1'),{cache:'no-store',signal:AbortSignal.timeout(8000)})
  if(!res.ok)throw Error()
  const data=await res.json(),i=data.info
  $('dash').hidden=$('export').hidden=!i
  if(!i){$('period').textContent=legacy||archive?'Архив этого теста не найден.':'Симулятор ещё не запускался.';return}
  $('period').textContent=date(i.start)+' — '+date(i.end)+' МСК · Срез '+date(i.last)
  $('state').classList.toggle('warn',i.stale)
  $('state').textContent=i.stale?'Нет свежих данных':i.done?'Завершён':'● Идёт проверка'
  const version=JSON.stringify(data)
  if(previous===version)return
  previous=version
  latest=data
  show(data)
 }catch{$('period').textContent='Нет связи с симулятором. Повторяем запрос…';$('state').textContent='Нет связи'}
 finally{setTimeout(refresh,10000)}
}
refresh()

function duration(r){return r.last-r.start}
function lifeRows(i){
 return i.lifetimes.filter(r=>(!$('lifeSport').value||r.game===$('lifeSport').value)&&(!$('marketFilter').value||r.venue===$('marketFilter').value)&&
  (!$('phase').value||String(r.stage)===$('phase').value))
}
function fields(r){
 return [date(r.start),r.title,r.venue==='poly'?'Polymarket':'Predict.fun',r.team,r.stage?'Лайв':'Прематч',
  duration(r).toFixed(1),r.peak.toFixed(2),({open:'Активна',closed:'Ниже порога',gap:'Нет данных',end:'Конец теста'})[r.status]]
}
function showLife(i){
 const signals=lifeRows(i)
 const times=signals.filter(r=>r.status==='closed').map(duration).sort((a,b)=>a-b)
 const n=times.length,active=signals.filter(r=>r.status==='open').length
 const median=n?(times[Math.floor((n-1)/2)]+times[Math.floor(n/2)])/2:null
 const stats=[['Активны на срезе',active],['Завершены',n],['Прерваны',signals.length-active-n],
  ['Медиана',n?median.toFixed(1)+' с':'—'],['Держались ≥ 10 с',n?Math.round(times.filter(t=>t>=10).length/n*100)+'%':'—']]
 const bins=[0,2,5,10,30,60,Infinity]
 $('lifeStats').innerHTML='<div class="lifeGrid">'+stats.map(([k,v])=>`<div>${k}<b>${v}</b></div>`).join('')+'</div>'+
 (n?'<div class="lifeGrid bins">'+bins.slice(1).map((max,j)=>{
  const count=times.filter(t=>t>=bins[j]&&t<max).length
  return `<div>${max===Infinity?'≥ 60':bins[j]+'–'+max} с <strong>${count}</strong><div><i style="width:${100*count/n}%"></i></div></div>`
 }).join('')+'</div>':'')+
 '<p class="notice">'+(!signals.length?'Пока нет подтверждённых сигналов по этому фильтру. ':'')+
 'В статистику длительности входят только сигналы с наблюдаемым падением ниже порога. Пропуски данных и конец теста отмечены отдельно. Один замер даёт 0 с наблюдения.</p>'
 $('lifeCSV').disabled=!signals.length
 $('episodes').innerHTML=signals.slice(0,100).map(r=>{
  const [stamp,title,venue,team,mode,seconds,peak,status]=fields(r).map(esc)
  return `<div class="episode"><div><b>${title}</b><small>${stamp} МСК · ${mode} · ${venue} · ${team}</small></div><div><b>${seconds} с · пик ${peak}%</b><small>${status}</small></div></div>`
 }).join('')+(signals.length>100?'Последние 100 записей. Полный список в CSV.':signals.length?'':'Нет записей')
}
$('lifeSport').onchange=$('phase').onchange=$('marketFilter').onchange=()=>showLife(latest.info)
$('lifeCSV').onclick=()=>{
 const lines=[['Старт МСК','Матч','Биржа','Команда на бирже','Стадия','Наблюдение, с','Пик ROI, %','Статус'],...lifeRows(latest.info).map(fields)]
 const quote=s=>'"'+s.replace(/^([\s]*[=@+\-])/,"'$1").replaceAll('"','""')+'"'
 const url=URL.createObjectURL(new Blob(['\ufeff'+lines.map(row=>row.map(quote).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'}))
 const a=document.createElement('a')
 a.href=url
 a.download='Edgeflow-lifetimes.csv'
 a.click()
 setTimeout(()=>URL.revokeObjectURL(url),5000)
}
