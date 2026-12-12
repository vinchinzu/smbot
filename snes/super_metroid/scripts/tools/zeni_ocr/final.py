import json, csv, re
ev=json.load(open('events.json'))
# drop single-sample noise equal to a neighbour's value
out=[]
for k,e in enumerate(ev):
    p=ev[k-1] if k else None; n=ev[k+1] if k+1<len(ev) else None
    if e['n']==1 and ((p and p['sec']==e['sec']) or (n and n['sec']==e['sec'])): continue
    out.append(e)
# merge adjacent same-name visits (OCR noise), keep best-supported value
m=[]
for e in out:
    if m and m[-1]['name']==e['name']:
        if e['n']>m[-1]['n']: e['ts']=m[-1]['ts']; m[-1]=e
        continue
    m.append(e)
for e in m:
    e['name']=re.sub(r'^lce ','Ice ',e['name']); e['name']=e['name'].replace('Plowerhouse','Power House') if False else e['name']
    e['note']=''
    if e['sec']>600 and e['name']=='Botwoon Hallway':
        e['note']='overlay glitch (RTA 1095s, Lag 65536f); IGT 5:19f -> 5.32s'; e['sec']=5.32
rows=[(i+1,f"{int(e['ts']//60)}:{e['ts']%60:04.1f}",e['name'],e['sec'],e['note']) for i,e in enumerate(m)]
with open('/home/v/01_projects/11_games/super_metroid/snes/super_metroid/docs/research/54_zeni_room_times.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(['seq','video_ts','room','rta_sec','note']); w.writerows(rows)
print(len(rows), sum(r[3] for r in rows))
for r in rows: print(r)
