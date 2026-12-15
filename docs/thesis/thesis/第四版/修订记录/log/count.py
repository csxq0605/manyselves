import re,sys
t=open(sys.argv[1],encoding='utf-8').read()
han=lambda s:len(re.findall(r'[一-鿿]',s))
lines=t.split('\n')
dn=[l for l in lines if l.startswith('> 绘图说明')]
print('total',han(t),'drawing',han('\n'.join(dn)),'without',han(t)-han('\n'.join(dn)))
for l in dn: print(' fig note',han(l))
