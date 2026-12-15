import re,sys
t=open(sys.argv[1]).read()
for m in re.finditer(r"\$\$(.*?)\$\$",t,re.S):
    s=m.group(1); tag=re.search(r"tag\{([\d.]+)\}",s)
    l=len(re.findall(r"\\left",s)); r=len(re.findall(r"\\right",s))
    x=re.sub(r"\\[{}]","",s)
    print(tag.group(1) if tag else '?', 'left/right',l, r, 'paren',s.count('(')-s.count(')'), 'sq',s.count('[')-s.count(']'), 'brace',x.count('{')-x.count('}'), 'escbrace',s.count('\\{')-s.count('\\}'), 'bar', s.count('|')%2)
