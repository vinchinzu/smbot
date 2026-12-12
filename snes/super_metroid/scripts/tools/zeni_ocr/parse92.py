import re, collections, difflib, json
rows=[]
for l in open('ocr_raw.txt'):
    i,t=l.rstrip('\n').split('|',1)
    m=re.match(r"^\s*(.+?)\s*[;:<]?\s*\|?\s*R.?TA:?\s*(.*)$",t)
    if not m: continue
    name=re.sub(r'[^A-Za-z0-9 \'\-]','',m.group(1)).strip()
    name=re.sub(r'\s+[A-Za-z|]$','',name)
    if name.startswith('-') or len(name)<3: continue
    rest=m.group(2)
    s2=re.match(r"[^()]*\(\s*(\d*\.?\d+)\s*sec\)",rest)
    f=re.match(r"\s*(\d{1,3})[:'’°\-\*\.]{1,2}(\d{2})\D",rest+' ')
    fr=int((int(f.group(1))*60+int(f.group(2)))/60*100)/100 if f and int(f.group(2))<60 else None
    sec=float(s2.group(1)) if s2 else fr
    if sec is None: continue
    if fr is not None and sec<fr-0.1 : sec=fr
    rows.append((int(i)/3.0,name,sec,t))
# cluster names
canon=[]
def cn(n):
    for c in canon:
        if difflib.SequenceMatcher(None,n.lower(),c.lower()).ratio()>0.93: return c
    canon.append(n); return n
ev=[]
for ts,n,s,t in rows:
    n=cn(n)
    if ev and ev[-1]['name']==n and ev[-1]['sec']==s:
        ev[-1]['n']+=1; ev[-1]['last']=ts
    else: ev.append(dict(ts=ts,last=ts,name=n,sec=s,n=1,raw=t))
json.dump(ev,open('events.json','w'))
for e in ev:
    print(f"{int(e['ts']//60):02d}:{e['ts']%60:05.2f} n={e['n']:3d} {e['name']:32s} {e['sec']}")
