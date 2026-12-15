'use strict'
const $=id=>document.getElementById(id)
const cash=n=>n==null?'—':'$'+(n/100).toFixed(2)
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
 $('profit').textContent=(sum?'+':'')+cash(sum)
 $('from').textContent=date(a)
 $('to').textContent=date(info.last)
 let path='M0 125'
 for(const [t,n] of points)path+=' H'+(800*(t-a)/(b-a)).toFixed(2)+' V'+(125-118*n/Math.max(sum,1)).toFixed(2)
 $('chart').innerHTML=pairs.length?`<svg viewBox="0 0 800 130" preserveAspectRatio="none" role="img" aria-label="Накопленная прибыль пар">
 <defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="#49e4b7" stop-opacity=".35"/><stop offset="1" stop-color="#49e4b7" stop-opacity=".01"/></linearGradient></defs>
 <path d="M0 8H800 M0 47H800 M0 86H800 M0 125H800" stroke="#304050" stroke-dasharray="4 6"/>
 <path d="${path} V130 H0 Z" fill="url(#shade)"/><path d="${path}" stroke="#49e4b7" stroke-width="2.5" fill="none" vector-effect="non-scaling-stroke"/></svg>`:'Пока нет пар, прошедших обе проверки'
}
function render(){
 const q=$('search').value.toLowerCase().trim(),venue=$('venue').value
 const list=rows.filter(r=>(!venue||r.venue===venue)&&[r.title,r.a,r.b].join(' ').toLowerCase().includes(q)
  &&(filter==='all'||(filter==='pair'?r.status==='both':r[filter])))
 $('count').textContent=list.length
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
    <span class="${r.failed?'bad':r.status==='both'?'ok':''}">${r.label}<small>${r.risk?'Риск '+cash(r.risk):r.status==='both'?(r.active?'В работе':'Разблокировано'):''}</small></span>
    <b>${r.profit==null?'—':'+'+cash(r.profit)}<small>Детали ⌄</small></b></summary>
    <div class="more">${esc(details.join(' · '))}</div></details>`
 }).join('')||'<p>Нет записей по выбранным условиям</p>'
}
$('search').oninput=$('venue').onchange=render
$('tabs').onclick=e=>{
 if(!e.target.dataset.f)return
 filter=e.target.dataset.f
 for(const btn of $('tabs').children)btn.classList.toggle('on',btn.dataset.f===filter)
 render()
}
const legacy=new URLSearchParams(location.search).get('legacy')==='1'
let order='exchange',latest
if(legacy)$('export').href+='?legacy=1'
function show(data){
 const i=data.info
 const models=i.models
 if(models){
   $('models').innerHTML=Object.entries(models).map(([k,v])=>{
    const rate=v.rate==null?'—':v.rate.toFixed(1)+'%'
    const slip=v.slip==null?'—':v.slip.toFixed(3)+' ¢'
    return `<button data-order="${k}" class="${k===order?'on':''}"><b>${k==='duel'?'Duel → Биржа':'Биржа → Duel'}</b> · +${cash(v.profit)}
    <small>Пар ${v.pairs} · ${rate} завершённых попыток · без покрытия ${v.exposed}</small>
    <small>Риск ${cash(v.risk)} · изменение цены ${slip} · без средств ${v.funds}</small></button>`
   }).join('')+(i.legacy?'<a href="/simulator?legacy=1">Предыдущий эксперимент ↗</a>':'')
 }else if(legacy)$('models').innerHTML='<a href="/simulator">← К парному тесту</a>'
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
  const res=await fetch('/api/simulator'+(legacy?'?legacy=1':''),{cache:'no-store',signal:AbortSignal.timeout(8000)})
  if(!res.ok)throw Error()
  const data=await res.json(),i=data.info
  $('dash').hidden=$('export').hidden=!i
  if(!i){$('period').textContent='Симулятор ещё не запускался.';return}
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
