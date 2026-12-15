import json,sys,subprocess,time
for doi in sys.argv[1:]:
    p=subprocess.run(["curl","-sS","-m","40","https://api.crossref.org/works/"+doi],capture_output=True,text=True)
    try: m=json.loads(p.stdout)['message']
    except Exception as e: print('==',doi,'FAIL',p.stdout[:200]); continue
    au=[ (a.get('family','')+', '+a.get('given','')) if 'family' in a else a.get('name','?') for a in m.get('author',[])]
    print('==',doi,'|',m.get('type'),'|',m.get('title'),'|',m.get('container-title'),'|vol',m.get('volume'),'|iss',m.get('issue'),'|pg',m.get('page'),'|art',m.get('article-number'),'|',m.get('published',{}).get('date-parts'),'|issued',m.get('issued',{}).get('date-parts'),'|publisher',m.get('publisher'))
    print('   n=%d'%len(au),'; '.join(au))
    ev=m.get('event'); 
    if ev: print('   event:',ev.get('name'),ev.get('location'))
    time.sleep(1)
