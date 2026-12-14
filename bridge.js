let engine
window.localScan=(_,options)=>new Promise((resolve,reject)=>{
  const task=engine??=new Worker('worker.js')
  const fail=()=>{
    task.terminate()
    engine=null
    reject(Error('Нет связи с движком сканера. Проверьте подключение к интернету.'))
  }
  options.signal.addEventListener('abort',fail,{once:true})
  task.onerror=fail
  task.onmessage=({data})=>{
    options.signal.removeEventListener('abort',fail)
    resolve({ok:true,json:()=>JSON.parse(data)})
  }
  task.postMessage(options.body)
})
