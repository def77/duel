importScripts('https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.js')
const ready=(async()=>{
  const py=await loadPyodide()
  const src=await fetch('engine.py')
  await py.runPythonAsync(await src.text())
  return py
})()
onmessage=async({data})=>{
  try{
    const py=await ready
    py.globals.set('request',data)
    postMessage(await py.runPythonAsync('await run(request)'))
  }catch(e){
    console.error(String(e))
    postMessage(JSON.stringify({error:'Не удалось запустить сканер. Обновите страницу.'}))
  }
}
