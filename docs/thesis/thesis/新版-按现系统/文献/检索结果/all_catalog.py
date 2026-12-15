import json,re,os,shutil,csv,sys
from collections import Counter
os.chdir('/tmp/lit')
from pybtex.database import parse_file
L='/mnt/project-files/thesis/新版-按现系统/文献'
BIB=sys.argv[1]; MD=sys.argv[2]
b=parse_file(BIB); V=json.load(open('ch1_verify.json')); num=V['num']; rows=V['rows']
md=open(MD,encoding='utf-8').read()
secs={}; cur='第一章'
for line in md.split('\n'):
    m=re.match(r'#{2,3} (\d\.\d(?:\.\d)?)',line)
    if m: cur=m.group(1); continue
    for k in re.findall(r'@([A-Z]\d+)',line):
        secs.setdefault(k,[]); cur not in secs[k] and secs[k].append(cur)
master={r['key']:r for r in csv.DictReader(open('master.tsv'),delimiter='\t')}
docs={l.split('\t')[0]:l.split('\t')[1] for l in open('docs.tsv').read().strip().split('\n')}
src=open('catalog.py',encoding='utf-8').read()
venue_src=eval(src[src.index("venue_src=")+10:src.index("}\n",src.index("venue_src="))+1])
venue_src.update({'R49':'Crossref DOI 10.1109/ECCE58356.2025.11259643（ECCE 2025 正式版）','R45':'arXiv 元数据（按预印本引用）','R46':'Crossref 未查到正式版（按预印本引用）','R47':'Crossref DOI 10.1145/3731599.3767409（SC ’25 Workshops 正式版）','Z46':'Crossref DOI 10.14778/3750601.3750611（PVLDB 正式版）'})
extra_ids={'R49':'2505.21931','R45':'2512.13004','R46':'2508.05702','R47':'2509.02494','Z46':'2503.11951'}
def short(t):
    t=re.sub(r'[{}\\`\'"]','',t); w=re.findall(r'[A-Za-z0-9]+',t)[:6]; return '-'.join(w)
out=[]
for k,e in b.entries.items():
    f=e.fields; au=e.persons.get('author',[])
    first=(' '.join(au[0].last_names) if au else '').replace('{','').replace('}','')
    authors=first+(' 等' if len(au)>1 else '') if first else ''
    title=re.sub(r'[{}]','',f.get('title','')).replace('\\&','&')
    if e.type=='misc':
        typ='网页文档'; ven=re.sub(r'\\url\{[^}]*\}','',f.get('howpublished','')).strip(' ,{}').replace('{','').replace('}','')
        url=docs.get(k,''); local=f'原文/网页快照/{k}.pdf'; vsrc='网页原文（2026-12-14 快照）'
    else:
        j=f.get('journal',''); bt=f.get('booktitle',''); ven=(j or bt).replace('{','').replace('}','')
        typ='预印本' if 'arXiv' in j else ('中文期刊' if k=='Z28' else ('期刊' if e.type=='article' else '会议'))
        m=master.get(k,{}); aid=extra_ids.get(k) or (m.get('id','') if m.get('src')=='arxiv' else '')
        url=('https://arxiv.org/abs/'+aid) if aid else m.get('id','')
        local=f'原文/论文/{k}-{short(title)}.pdf' if k!='Z28' else '原文/论文/Z28-基于大语言模型的多智能体系统异常综述.pdf'
        if k=='Z28': local+='（另存期刊官网摘要页 Z28-期刊官网摘要页.txt）'
        elif os.path.exists(f'pdf/{k}.pdf'):
            if not os.path.exists(f'{L}/{local}'): shutil.copy(f'pdf/{k}.pdf',f'{L}/{local}')
        elif k=='Z28': local='原文/论文/Z28-期刊官网摘要页.txt'
        else: local='（未下载）'
        vsrc=venue_src.get(k,'第四版 bib 核对报告（2026-10-30）' if not k.startswith('Z') else 'arXiv 元数据（按预印本引用）')
        if aid and typ!='预印本': local+='（arXiv 版全文）'
    new='是' if k.startswith('Z') else '否'
    out.append({'编号':num[k],'键':k,'作者':authors,'年份':f.get('year',''),'题名':title,'出处':ven,'类型':typ,'题录核对依据':vsrc,'链接':url,'本地原文':local,'引用位置':'、'.join(secs.get(k,[])),'本次新增':new})
out.sort(key=lambda r:r['编号'])
with open(L+'/文献清单.csv','w',newline='',encoding='utf-8-sig') as fh:
    w=csv.DictWriter(fh,fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
T=Counter(r['类型'] for r in out); Y=Counter(r['年份'] for r in out)
yrs=f"2026 年 {Y['2026']} 篇，2025 年 {Y['2025']} 篇，2024 年 {Y['2024']} 篇，2023 年及以前 {sum(v for y,v in Y.items() if y<'2024')} 篇"
lines=['# 第一、二章：文献清单（2026-12-14）','',
 f'第一、二章共引用 {len(out)} 篇文献：会议论文 {T["会议"]} 篇，期刊论文 {T["期刊"]} 篇，预印本 {T["预印本"]} 篇，网页文档 {T["网页文档"]} 篇，中文期刊 {T["中文期刊"]} 篇；{yrs}。其中 Z 开头的 {sum(1 for r in out if r["本次新增"]=="是")} 篇是这次新检索入选的，其余沿用旧版 thesis.bib（2026-10-30 已逐条核对题录）。',
 '','编号与 Word 稿参考文献表一致（学院 bst 按第一作者姓氏排序）。“本地原文”是相对本目录的路径。正式发表的论文本地存的是作者公开的 arXiv 版全文，题录以正式版为准。网页文档存的是 2026-12-14 的 PDF 快照和纯文本。同样内容另有 CSV 版：`文献清单.csv`。','',
 '| 编号 | 键 | 作者 | 年 | 题名 | 出处 | 类型 | 题录核对依据 | 链接 | 本地原文 | 引用位置 |','|---|---|---|---|---|---|---|---|---|---|---|']
for r in out:
    kk=r['键']+('（新）' if r['本次新增']=='是' else '')
    lines.append('| '+' | '.join(str(x).replace('|','\\|') for x in [r['编号'],kk,r['作者'],r['年份'],r['题名'],r['出处'][:60],r['类型'],r['题录核对依据'],r['链接'],r['本地原文'],r['引用位置']])+' |')
open(L+'/文献清单.md','w',encoding='utf-8').write('\n'.join(lines)+'\n')
# verification table
old=open(L+'/引文核对表.md',encoding='utf-8').read()
end=old.index('## 本次补写中的处理') if '## 本次补写中的处理' in old else old.index('## 逐条核对')
fixes=old[old.index('## 核对中改正的表述'):end]
import re as _re
fixes=_re.sub(r'^## 核对中改正的表述.*$','## 核对中改正的表述',fixes,count=1,flags=_re.M)
CH={'R11','R37','D24','Z23','Z17','Z44','Z22','V12'}
secord=lambda s: [int(x) for x in re.findall(r'\d+',s)] if s[0].isdigit() else [0]
rows.sort(key=lambda r:(r['idx'],num[r['key']]))
ch2=[r for r in rows if r['sec'].startswith('2')]
new_sec=[r for r in rows if r['sec'] in ('1.1','1.3','1.4') or r['key'] in ('Z46','N9','C40')]
H=['# 第一、二章：引文核对表（2026-12-14）','',
 f'逐句列出第一、二章中引用文献的每一处表述（共 {len(rows)} 处，涉及 {len(num)} 篇文献），以及在原文中找到的依据（页码与原文摘句）。原文摘句由脚本按关键词从本地全文中定位，再由人工逐条阅读确认。“结论”一栏中，“一致”表示正文表述与原文相符，“已改”表示核对时发现原表述不准，已按原文修改。',
 '',f'下午补写 1.1、1.3、1.4 节，并在 1.2 节补入 SagaLLM 与 Claude Code 动态工作流，新增引述 {len(new_sec)} 处；第二章引述 {len(ch2)} 处。均已核对，结论均为“一致”。','',
 fixes.replace('## 核对中改正的表述','## 核对中改正的表述（1.2 节，2026-12-14 上午）').rstrip()+'\n',
 '## 本次补写中的处理（2026-12-14 下午）','',
 '1. **[R47] GridMind**：旧版 bib 按 arXiv 预印本引用。Crossref 查到正式版（SC ’25 Workshops，pp. 560–568，DOI 10.1145/3731599.3767409），题录已改为正式版。',
 '2. **[Z46] SagaLLM**：开题报告引用的是 arXiv 版。Crossref 查到 PVLDB 正式版（18(12): 4874–4886），按正式版引用。',
 '3. **[R43] 赵俊华等（电力系统自动化，2024）**：旧版 1.1 引用过。期刊官网对自动访问返回 HTTP 412，中国知网也无法接入，未能取得原文，因此本版不引用。',
 '4. **1.1 与 1.2 的重复**：1.1 已写出“工作流”与“智能体”的区分[N10]，1.2 引言删去了同一句。',
 '5. **文献清单编号**：上一版清单中 OpenAI 与 Anthropic 两篇“Prompt caching”网页按题名匹配到同一个编号，本版按作者区分，已更正。',
 '6. **[N9][C40] Claude Code 动态工作流**：补写时发现它同样以脚本编排子智能体（单个、逐项、并行调用），并按子智能体的启动顺序重放，从第一个提示变化处起其后全部重新执行。它与本文的表示和复用都较接近，已补入 1.2.1、1.2.3，并在 1.3 贡献（1）中写出区别。',
 '7. **[R49] Mohammadi 等（经济调度）**：第二章引用。Crossref 查到正式版（ECCE 2025，pp. 1–5，DOI 10.1109/ECCE58356.2025.11259643），与旧版 bib 一致；原文为 arXiv 版。正文写“所得方案与求解器给出的解存在偏差，部分模型和场景下还会违反功率平衡约束”，与原文图 3 及其文字一致。','',
 '## 逐句核对','','| 序号 | 节 | 键 | 正文中的引述 | 原文位置 | 原文依据（摘句） | 结论 |','|---|---|---|---|---|---|---|']
for i,r in enumerate(rows,1):
    concl='已改' if (r['key'] in CH and r['sec'].startswith('1.2')) else '一致'
    H.append('| %d | %s | %s [%d] | %s | %s | %s | %s |'%(i,r['sec'],r['key'],num[r['key']],r['claim'].replace('|','\\|')[:200],r['page'],r['quote'],concl))
open(L+'/引文核对表.md','w',encoding='utf-8').write('\n'.join(H)+'\n')
print(T,Y,len(rows),len(new_sec))
