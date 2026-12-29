// Apply the account palette before first paint, independently of journal layout.
(()=>{
 const root=document.documentElement, account=window.edgeAccount
 const key=(account&&!account.admin?'user-'+account.uid+'-':'')+'edge-theme'
 const names=['graphite','lavender','white']
 let saved
 try{saved=localStorage.getItem(key)}catch{}
 function apply(name){
   root.dataset.theme=names.includes(name)?name:'graphite'
   for(const button of document.querySelectorAll('[data-palette]'))
     button.setAttribute('aria-pressed',String(button.dataset.palette===root.dataset.theme))
 }
 apply(account?.settings?.theme??saved)
 addEventListener('storage',e=>{if(e.key===key)apply(e.newValue)})
 addEventListener('DOMContentLoaded',()=>{
   const tabs=[...document.querySelectorAll('[data-pane]')]
   if(!tabs.length)return
   apply(root.dataset.theme)
   document.querySelector('.closeTheme').onclick=()=>document.getElementById('settings').close()
   function show(tab){
     for(const b of tabs){
       b.setAttribute('aria-pressed',String(b===tab))
       document.getElementById(b.dataset.pane).hidden=b!==tab
     }
   }
   for(const tab of tabs)tab.onclick=()=>show(tab)
   document.getElementById('settings').addEventListener('close',()=>show(tabs[0]))
   for(const b of document.querySelectorAll('[data-palette]'))b.onclick=()=>{
     const name=b.dataset.palette
     apply(name)
     try{localStorage.setItem(key,name)}catch{}
     if(account)window.saveSetting('theme',name)
   }
 })
})()
