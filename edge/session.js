(()=>{
 const uid=String(window.edgeAccount.uid)
 const request=window.fetch.bind(window)
 window.fetch=async (url,options={})=>{
   const target=new URL(url,location.href)
   if(target.origin!==location.origin)return request(url,options)
   const headers=new Headers(options.headers)
   headers.set('X-Account',uid)
   const res=await request(url,{...options,headers})
   if(res.status===401||res.status===403)location.replace('/login')
   return res
 }
 let pending=Promise.resolve()
 window.saveSetting=(key,value)=>{
   pending=pending.then(async()=>{
     const r=await fetch('/api/settings',{method:'POST',headers:{'X-Scan':'1','Content-Type':'application/json'},
       body:JSON.stringify({key,value}),keepalive:true})
     if(!r.ok)throw Error()
   }).catch(()=>{document.getElementById('notice').textContent='Не удалось синхронизировать настройки.'})
 }
 window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
 async function check(){
   try{
     const r=await fetch('/api/account')
     if(r.ok&&String((await r.json()).uid)!==uid)location.replace('/')
   }catch{}
 }
 setInterval(check,30000)
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)check()})
})()
