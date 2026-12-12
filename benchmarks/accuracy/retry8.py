import json,sys,time
sys.path.insert(0,sys.argv[1])
from PIL import Image
from recognition import search_regions, Model
data,resf=sys.argv[2],sys.argv[3]
rows=json.load(open(resf))
for r in rows:
    f=r['quick'] if r['quick']['status'] in('found','ambiguous') else r['full']
    if f['status']!='incomplete': continue
    fr=Image.open(f"{data}/{r['id']}_screen.png").convert('RGB'); m=Model(Image.open(f"{data}/{r['id']}_tmpl.png").convert('RGB'))
    t=time.perf_counter()
    x=search_regions(fr,m,[dict(rect=(0,0,fr.width,fr.height),dpi=96,device='b')],(0,0),(.8,.9,1.,1.1,1.2),96,.9,(.5,.5),None,budget=8,quick=False,fast=True)
    r['full']=dict(status=x['status'],point=list(x['point']) if x['point'] else None,score=float(x['score'] or 0),ms=r['full']['ms']+round((time.perf_counter()-t)*1000,1))
json.dump(rows,open(resf.replace('.json','_b8.json'),'w'))
