import json, subprocess, re
toc=json.load(open('toc.json',encoding='utf-8'))
n=int(re.search(r'Pages:\s+(\d+)',subprocess.run(['pdfinfo','НИР7_Семенов.pdf'],capture_output=True,text=True).stdout).group(1))
txt=[subprocess.run(['pdftotext','-f',str(i),'-l',str(i),'-layout','НИР7_Семенов.pdf','-'],capture_output=True,text=True).stdout for i in range(1,n+1)]
norm=lambda s: re.sub(r'\s+',' ',s).strip()
pages={}
start=2
for e in toc:
    key=e['text']; probe=norm(key.split('.')[0] if key.startswith('ПРИЛОЖЕНИЕ') else key)[:45]
    for i in range(start-1,n):
        hit=[l for l in txt[i].split('\n') if probe[:30] in norm(l) and not re.search(r'\.{4,}|\s\d+\s*$', l)]
        if hit and not (key in ('РЕФЕРАТ','СОДЕРЖАНИЕ') and False):
            pages[key]=i+1; start=i+1; break
    else: print('NOT FOUND',key)
pages['__total']=n; pages['__figs']=6; pages["__tables"]=16
json.dump(pages,open('pages.json','w',encoding='utf-8'),ensure_ascii=False)
for e in toc: print(pages.get(e['text']), e['level'], e['text'])
