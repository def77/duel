import json, tempfile, os
from pathlib import Path

FIELDS='id key title group active home_team away_team tournament live commence_time last_update name price suspended status sport_key sport_title'.split()

def select(obj):
    if isinstance(obj,list):
        return [select(v) for v in obj[:300]]
    if not isinstance(obj,dict):
        return None
    data={k:obj[k] for k in FIELDS if k in obj and isinstance(obj[k],(str,int,float,bool))}
    for k in ('bookmakers','markets','outcomes'):
        if k in obj:
            data[k]=select(obj[k])
    return data

def trace(read,records):
    def call(path):
        result=read(path)
        records[path]=select(result)
        return result
    return call

def save(records,data,secret):
    report={'requests':records,'result':{k:v for k,v in data.items() if k!='items'}}
    report['matches']=[{k:v for k,v in m.items() if k in ('title','error','stamp','odds','teams')} |
        {'prices':[x['avg'] if x else None for x in m.get('values',[])]} for m in data.get('items',[])]
    body=json.dumps(report,ensure_ascii=False)
    if secret:
        body=body.replace(secret,'[hidden]')
    folder=Path(__file__).parent/'work'
    folder.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=folder,delete=False) as f:
        f.write(body)
    os.replace(f.name,folder/'diagnostic.json')
