import json,sys,urllib.parse,subprocess,time
qs=json.load(open(sys.argv[1]))
res={}
for k,q in qs.items():
    url="https://dblp.org/search/publ/api?format=json&h=8&q="+urllib.parse.quote(q)
    for attempt in range(3):
        p=subprocess.run(["curl","-sS","-m","30",url],capture_output=True,text=True)
        try:
            d=json.loads(p.stdout); break
        except Exception: time.sleep(3); d=None
    hits=(d or {}).get('result',{}).get('hits',{}).get('hit',[]) if d else []
    res[k]=[]
    print('=====',k,q)
    for h in hits:
        i=h['info']; a=i.get('authors',{}).get('author',[])
        if isinstance(a,dict): a=[a]
        res[k].append(i)
        print('  ',i.get('key'),'|',i.get('venue'),'|',i.get('year'),'|',i.get('type'),'|',i.get('title'),'| n=',len(a))
    time.sleep(1.5)
json.dump(res,open(sys.argv[2],'w'),ensure_ascii=False,indent=1)
