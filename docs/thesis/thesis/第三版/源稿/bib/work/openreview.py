import json,sys,subprocess,time,urllib.parse
def get(url):
    p=subprocess.run(["curl","-sS","-m","40",url],capture_output=True,text=True)
    try: return json.loads(p.stdout)
    except Exception: return {'_raw':p.stdout[:300]}
for arg in sys.argv[1:]:
    if arg.startswith('id='):
        fid=arg[3:]
        d=get("https://api2.openreview.net/notes?id="+fid)
        notes=d.get('notes',[])
        if not notes:
            d=get("https://api.openreview.net/notes?id="+fid); notes=d.get('notes',[])
    else:
        q=arg[2:]
        d=get("https://api2.openreview.net/notes/search?term="+urllib.parse.quote(q)+"&type=terms&content=all&source=forum&limit=8")
        notes=d.get('notes',[])
    if not notes: print('==',arg,'NONE',str(d)[:300]); continue
    for n in notes:
        c=n.get('content',{})
        val=lambda k: (c.get(k,{}).get('value') if isinstance(c.get(k),dict) else c.get(k))
        print('==',arg,'| id',n.get('id'),'| forum',n.get('forum'),'|',val('title'),'|venue:',val('venue'),'|',val('venueid'))
        a=val('authors') or []
        a=[x if isinstance(x,str) else str(x) for x in a]; print('   n=%d'%len(a),'; '.join(a))
        bt=val('_bibtex')
        if bt: print('   BIB:',' '.join(bt.split())[:600])
    time.sleep(1)
