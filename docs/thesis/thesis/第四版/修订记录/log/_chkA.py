import re,collections,sys
t=open(sys.argv[1],encoding='utf-8').read()
t2=re.sub(r'\$\$.*?\$\$','',t,flags=re.S); t2=re.sub(r'\$[^$]*\$','',t2); t2=re.sub(r'\[@[^\]]*\]','',t2)
print(collections.Counter(re.findall(r'[A-Za-z][A-Za-z0-9_./-]+',t2)))
print(len(re.findall(r'【[^】]*】',t)), re.findall(r'【[^】]*】',t))
for s in re.split(r'[。！？\n]',t2):
    if len(re.findall(r'[一-鿿]',s))>100 and not s.startswith('|'): print(len(s),s[:60])
print('hanzi',len(re.findall(r'[一-鿿]',t)))
print('bold',t.count('**'),'code',t.count('`'))
