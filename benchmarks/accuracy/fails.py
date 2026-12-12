import json,sys
data,res=sys.argv[1],sys.argv[2]
cases={c['id']:c for c in json.load(open(f'{data}/cases.json',encoding='utf-8'))}
def at(p,b):
    x,y,w,h=b; t=max(3,.15*min(w,h)); return p and abs(p[0]-x-w/2)<=t and abs(p[1]-y-h/2)<=t
for r in json.load(open(res)):
    c=cases[r['id']]; f=r['quick'] if r['quick']['status'] in('found','ambiguous') else r['full']
    s=f['status']
    if c['expect']=='none': bad= s=='found'
    elif c['expect']=='dup_decoy': bad= s=='found' and at(f['point'],c['truth'][0])
    elif c['expect']=='double': bad= not(s=='ambiguous' or (s=='found' and any(at(f['point'],b) for b in c['truth'])))
    else: bad= not(s=='found' and at(f['point'],c['truth'][0]))
    if bad: print(r['id'],c['name'],c['kind'],s,f['point'],c['truth'][0] if c['truth'] else None)
