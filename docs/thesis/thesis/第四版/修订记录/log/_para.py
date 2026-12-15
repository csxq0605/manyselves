import sys,re
# usage: _para.py file repl.txt ; repl.txt blocks separated by lines '@@@'; each block: first line = unique prefix of paragraph to replace, rest = new paragraph
p=sys.argv[1]; t=open(p,encoding="utf-8").read().split("\n")
blocks=open(sys.argv[2],encoding="utf-8").read().strip().split("\n@@@\n")
for b in blocks:
    pre,new=b.split("\n",1)
    idx=[i for i,l in enumerate(t) if l.startswith(pre)]
    if len(idx)!=1: print("MISS",len(idx),pre); continue
    t[idx[0]]=new.strip()
open(p,"w",encoding="utf-8").write("\n".join(t))
