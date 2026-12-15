import re,glob,sys
S=sys.argv[1]
files=sorted(glob.glob(S+'/ch/ch*.md'))+[S+'/appendix/appendix.md']
for f in files:
    t=open(f).read()
    for m in re.finditer(r'\$\$(.+?)\$\$',t,re.S):
        e=m.group(1); ln=t[:m.start()].count('\n')+1
        nl=len(re.findall(r'\\left\b|\\left(?=[\(\[\|\.\\])',e)); nr=len(re.findall(r'\\right(?=[\)\]\|\.\\])',e))
        # strip \left \right, \{ \}, \langle etc. check sequence
        s=re.sub(r'\\(left|right|bigl|bigr|Bigl|Bigr)','',e)
        s=s.replace('\\{','⦃').replace('\\}','⦄').replace('\\langle','⟨').replace('\\rangle','⟩').replace('\\lfloor','⌊').replace('\\rfloor','⌋')
        # remove \[ ? none
        pairs={'(':')','[':']','{':'}','⦃':'⦄','⟨':'⟩','⌊':'⌋'}
        st=[];bad=None
        for i,ch in enumerate(s):
            if ch in pairs: st.append(ch)
            elif ch in pairs.values():
                if not st or pairs[st[-1]]!=ch: bad=(i,ch,s[max(0,i-30):i+5]);break
                st.pop()
        # interval [a,b] in 6.5 is legitimate pairing anyway
        print(f.split('/')[-1],ln,'left',nl,'right',nr,'OK' if (nl==nr and not st and not bad) else f'BAD {bad} stack={st}')
