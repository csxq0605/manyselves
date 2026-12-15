import re,sys,os
S="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad"
keys=sys.argv[1].split(',')
files={'O':'repos/lit-orchestration.md','D':'repos/lit-durability.md','C':'repos/lit-context.md','H':'repos/lit-harness.md','V':'repos/lit-verification.md','N':'thesis/ch6-baseline-eval-research.md','R':'thesis/refs.md'}
for k in keys:
    f=os.path.join(S,files[k[0]])
    lines=open(f,encoding='utf-8').read().split('\n')
    out=[]
    for i,l in enumerate(lines):
        if re.match(r'^(\*\*%s\*\*|%s )'%(k,k),l) or re.match(r'^[-*] \*\*%s\*\*'%k,l) or re.match(r'^\| ?%s ?\|'%k,l) or re.match(r'^%s[\.．、]'%k,l):
            blk=[l]
            for j in range(i+1,min(i+8,len(lines))):
                if re.match(r'^(\*\*[A-Z]\d+\*\*|#|[A-Z]\d+ )',lines[j]): break
                blk.append(lines[j])
            out.append('\n'.join(blk))
    print('#####',k,'(%d hits)'%len(out))
    for b in out: print(b[:1500]); print('--')
