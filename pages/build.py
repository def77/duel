"""Build the standalone Pages site under work/site. Run from repository root."""
import ast
import re
import shutil
from pathlib import Path

site=Path('work/site')
(site/'edge').mkdir(parents=True,exist_ok=True)
for f in ('inter.ttf','style.css','theme.css','theme.js','LUCIDE.txt','OFL.txt'):
    shutil.copy('edge/'+f,site/'edge')
for f in ('worker.js','bridge.js'):
    shutil.copy('pages/'+f,site)
(site/'.nojekyll').touch()
link='https://codespaces.new/def77/duel?ref=main'
html=Path('index.html').read_text().replace('"/edge/','"edge/').replace('<script defer','<script defer src="bridge.js"></script><script defer')
html=re.sub(r'<button id="(?:journalLink|simLink)".*?</button>','',html)
html=re.sub('<!--sports-->.*?<!--/sports-->','',html)
html=html.replace('<option value="both">Обе площадки</option>','')
html=html.replace('<option value="predict">Predict.fun</option>','')
html=re.sub(r'<a class="circle" href="edge/classic.html".*?</a>','',html)
html=html.replace('href="edge/classic.html">Калькулятор и DuelAPI ↗',f'href="{link}" target="_blank" rel="noopener">Полная версия в Codespaces ↗')
html=html.replace('<div id="notice"',f'<p class="hint">GitHub Pages · Сканирование работает в открытой вкладке. Для Predict.fun доступна <a href="{link}" target="_blank" rel="noopener">полная версия в GitHub Codespaces</a>.</p><div id="notice"')
(site/'index.html').write_text(html)
js=Path('edge/app.js').read_text()
js=js.replace("fetch('/scan',","window.localScan('/scan',").replace('Сверяем матчи и цены…','Загружаем движок и проверяем цены…')
js=re.sub(r'<a href="/edge/classic.html">.*?</a>', '',js)
(site/'edge/app.js').write_text(js)
# Share pricing, matching and validation with the server, without network credentials.
parts=[Path('pages/preamble.py').read_text()]
for module,names in [
 ('duel','norm team sport_game timestamp matches prices scan games'),
 ('direct','convert match_path convert_all evaluate BASE SPORTS'),
 ('scanner','markets calculate maker_quote quote price_books'),
 ('realtime','patch poly_event signature track')]:
    source=Path(module+'.py').read_text()
    for node in ast.parse(source).body:
        name=node.targets[0].id if isinstance(node,ast.Assign) else getattr(node,'name','')
        if name in names.split():
            code=ast.get_source_segment(source,node)
            if name=='markets':
                code='async '+code.replace('events = get(','events = await get(').replace("<15:","<45:")
            parts.append(code)
    if module=='duel': parts.append('duel=SimpleNamespace(scan=scan)')
parts.append(Path('pages/runtime.py').read_text())
result='\n\n'.join(parts)
compile(result,'engine.py','exec')
(site/'engine.py').write_text(result)
