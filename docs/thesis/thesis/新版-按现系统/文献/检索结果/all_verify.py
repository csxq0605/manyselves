# Per-sentence citation verification + catalog for the whole chapter 1
import re,os,json,csv,sys,shutil,subprocess
sys.path.insert(0,'/tmp/lit')
os.chdir('/tmp/lit')
MD=sys.argv[1]; BIB=sys.argv[2]; DOCX=sys.argv[3]; L='/mnt/project-files/thesis/新版-按现系统/文献'
src=open('verify.py',encoding='utf-8').read()
P=eval(src[src.index('P={')+2:src.index('\n}\n')+2])
P.update({'R45':r'review covers key application areas','R46':r'planning agent generates coordinated action sequences using power flow solvers',
 'R47':r'deterministic engineering solvers','Z46':r'Saga transactional pattern with persistent memory','N9':r'write its own harness on the fly','C40':r'agent\(\) spawns one subagent','R49':r'For power balance, the violations are higher'})
EXTRA={
 'R49':[('存在偏差',r'ground truth obtained from the Gurobi'),('功率平衡',r'For power balance, the violations are higher')],
 'R42':[('算术错误',r'logical and arithmetic mistakes')],
 'O63':[('同样的要求',r'must be deterministically replayable')],
 'O62':[('同样的要求',r'A Workflow Definition must be deterministic')],
 'D22':[('要求重答',r'reask the model')],
  'C40':[('编排脚本的动态',r'Claude writes the script for the task you describe'),('类似的约定',r'Math.random\(\), and a no-argument'),('逐项、并行调用编排',r'agent\(\) spawns one subagent'),('调度各自',r'agent\(\) spawns one subagent'),('循环、分支',r'holds the loop, the branching'),('启动顺序重放',r'replays the run in the order agents start'),('当前时间和随机数',r'Math.random\(\), and a no-argument'),('单独组装',r'agent\(\) spawns one subagent')],
 'R3':[('社会科学',r'social science, natural science, and engineering'),('规划行动',r'plan future actions')],
 'H34':[('能否分解',r'decomposable financial reasoning')],
 'H38':[('交接时会失真',r'telephone game'),('协调的开销',r'coordination than on actual work'),('保护上下文',r'Context protection')],
 'N11':[('累积',r'errors compound'),('成倍增加',r'15× more tokens'),('任务描述决定',r'describes them to subagents'),('主智能体的决策',r'describes them to subagents')],
 'R7':[('订阅',r'subscribe to relevant messages')],
 'O1':[('共享状态中的一个字段',r'history as a list of messages in state'),('共享状态或主智能体',r'history as a list of messages in state')],
 'D21':[('事后也难以确定',r'identifying the specific step of the error is challenging'),('相当困难',r'identifying the specific step of the error is challenging')],
 'Z29':[('类似的约定',r'determinism contract'),('事件溯源与确定性重放',r'append-?only event log')],
 'Z46':[('校验智能体',r'Saga transactional pattern with persistent memory'),('补偿',r'persistently stores goals')],
}
CHANGED={'R11','R37','D24','Z23','Z17','Z44','Z22','V12'}  # corrected during the 1.2 check (12-14 11:5x)
md=open(MD,encoding='utf-8').read()
# section of each sentence
sents=[];cur='第一章 引言'
for line in md.split('\n'):
    m=re.match(r'#{2,3} (\d\.\d(?:\.\d)?)',line)
    if m: cur=m.group(1); continue
    buf=''
    for s in re.split(r'(?<=[。；])',line):
        if not s.strip(): continue
        buf+=s.strip()
        if '[@' in s or s.strip().endswith('。'):
            sents.append((cur,buf)); buf=''
    if buf: sents.append((cur,buf))
keys=[]; [keys.append(k) for _,s in sents for k in re.findall(r'@([A-Z]\d+)',s) if k not in keys]
def text_of(k):
    for p in ('txt2/%s.txt'%k,'web/%s.txt'%k):
        if os.path.exists(p): return p,re.sub(r'[ \t\n\r]+',' ',open(p,encoding='utf-8',errors='ignore').read())
    return None,''
def find(k,pat):
    p,t=text_of(k)
    if not p: return '',''
    m=re.search(pat,t)
    if not m: return '',''
    pg=t[:m.start()].count('\f')+1
    q=re.sub(r'\s+',' ',t[max(0,m.start()-100):m.end()+140]).replace('|','\\|')
    return (('PDF 第 %d 页'%pg) if p.startswith('txt2') else '网页快照'), q[:320]
rows=[]
for k in keys:
    for idx,(sec,s) in enumerate(sents):
        if not re.search(r'@%s(?![0-9])'%k,s): continue
        claim=re.sub(r'\[@[^\]]+\]','',s)
        if k=='Z28':
            rows.append(dict(idx=idx,key=k,sec=sec,claim=claim,page='期刊网页摘要',quote='网页摘要：分析 7 个代表性系统 13,418 条轨迹，构建四类异常（模型理解与感知、智能体交互、任务执行、外部环境），感知与理解异常常为根因')); continue
        pats=[p for sub,p in EXTRA.get(k,[]) if sub in claim] or [P[k]]
        pages=[];quotes=[]
        for pt in pats:
            pg,q=find(k,pt)
            if q: pages.append(pg); quotes.append(q)
        rows.append(dict(idx=idx,key=k,sec=sec,claim=claim,page='；'.join(dict.fromkeys(pages)),quote=' …… '.join(quotes)))
miss=[(r['key'],r['sec']) for r in rows if not r['quote']]
print('rows',len(rows),'keys',len(keys),'missing',miss)
# reference numbers from the built docx
from docx import Document
d=Document(DOCX); ps=[p.text.strip() for p in d.paragraphs]
i=max(j for j,t in enumerate(ps) if t.replace(' ','')=='参考文献')
refs=[t for t in ps[i+1:] if t]
from pybtex.database import parse_file
b=parse_file(BIB)
def norm(s): return re.sub(r'[^0-9a-z一-鿿]','',s.lower())
num={}
for k,e in b.entries.items():
    tt=norm(re.sub(r'[{}\\]','',e.fields.get('title','')))[:40]
    hits=[n+1 for n,r in enumerate(refs) if tt and tt in norm(r)]
    if len(hits)==1: num[k]=hits[0]
    elif len(hits)>1:
        au=e.persons.get('author',[]); last=norm(''.join(au[0].last_names)) if au else ''
        h2=[h for h in hits if last in norm(refs[h-1])]; num[k]=h2[0] if h2 else hits[0]
print('refs',len(refs),'numbered',len(num),'unmatched',[k for k in b.entries if k not in num])
json.dump({'rows':rows,'num':num},open('/tmp/lit/ch1_verify.json','w'),ensure_ascii=False,indent=1)
