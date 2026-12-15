import re,collections
P='plan/按改完后写的清单.pre-integrate.md'
L=open(P,encoding='utf-8').read().split('\n')
# split sections
secs=collections.OrderedDict(); cur='_head'; secs[cur]=[]
for l in L:
    if l.startswith('## '): cur=l; secs[cur]=[]
    else: secs[cur].append(l)
def rows(lines):
    out=[]
    for l in lines:
        if l.startswith('|') and not l.startswith('|---'):
            c=[x.strip() for x in l.strip()[1:-1].split(' | ')]
            out.append(c)
    return out[1:] if out else out  # drop header
IDRE=r'(PR15-\d|[ABCDNX]\d+′?)'
master=collections.OrderedDict()
tier_of={}
for s,lines in secs.items():
    m=re.match(r'## ([1-6]) ',s)
    if not m: continue
    for c in rows(lines):
        if len(c)!=5: print('WARN cols',s,len(c),c[0][:20]); continue
        mid=re.match(IDRE,c[0]).group(1)
        master[mid]={'label':c[0],'after':c[1],'pos':c[2],'ev':c[3],'chg':c[4],'sec':s}
# registrations
reg=[]
for s,lines in secs.items():
    if not s.startswith('## 执笔登记'): continue
    src=re.search(r'（(write-[^，]+)',s).group(1)
    for c in rows(lines):
        if len(c)!=5: print('WARN reg cols',s,len(c),c[:2]); continue
        ids=re.findall(IDRE,c[2])
        reg.append({'pos':c[0],'claim':c[1],'ids':ids,'idtxt':c[2],'ev':c[3],'chg':c[4],'src':src})
# wording updates after integration (ch7/appendix rewording)
for r in reg:
    r['claim']=r['claim'].replace('只把各入口分派给通用运行绑定，','只把各入口分派给运行时提供的通用运行组件，').replace('入口交给通用运行绑定实例','入口交给通用运行组件实例').replace('运行绑定只把各入口分派给通用运行绑定实例','运行绑定只把各入口分派给通用运行组件实例')
for r in reg:
    if r['src']=='write-ch5' and r['pos'].startswith('导语'): r['pos']='第五章'+r['pos']
for r in reg:
    if r['pos'].startswith('摘要第 4 句'): r['pos']=r['pos'].replace('摘要第 4 句','摘要第 5 句（统稿核对句序）',1)
    elif r['pos'].startswith('摘要第 3 句'): r['pos']=r['pos'].replace('摘要第 3 句','摘要第 4 句（统稿核对句序）',1)
# 统稿补登
reg += [
 {'pos':'2.1 第二段，事件（2）（统稿补登）','claim':'“已有运行续跑时自动转为在原运行编号下重新执行，旧结果归档为上一版本”（作为对所有入口成立的系统性质）','ids':['N2'],'idtxt':'N2','ev':'配电渲染入口由能力自写的渲染运行时执行，不经通用运行组件的检查点与版本（见 N2 原条目）','chg':'见 N2 甲；作者选乙时本句不改，但须在 7.2.1 写明渲染入口的例外','src':'integrate'},
 {'pos':'4.1 末段、4.7.1 第一段（统稿补登）','claim':'“三类扰动都在同一份运行状态上处理……定义或代码变化后原位重执行为新版本”；“运行时在以下情形中把运行转为原位重执行”（对所有入口成立）','ids':['N2'],'idtxt':'N2','ev':'同上','chg':'见 N2 甲','src':'integrate'},
 {'pos':'7.3 第二段（统稿补登）','claim':'“两个能力的运行绑定都只把工具实现映射交给通用运行组件”（统稿时由“直接使用通用运行绑定”改写，含义不变，属现代码事实）；后半句“并各自在主控提示片段中说明……因此可以从主控对话启动”见上一行','ids':['X1'],'idtxt':'X1（前半句为现代码事实）','ev':'两个小型能力的运行绑定为工厂函数，交给通用运行组件（见 X1 原条目所引运行绑定）','chg':'前半句无需改动；后半句见 X1、A1','src':'integrate'},
]
# position normalization & sort key
CH_ORDER={'摘要':0,'中期':20,'附录':12}
def poskey(p):
    s=p
    m=re.match(r'(?:表|图)?\s*(\d+)\.(\d+)(?:\.(\d+))?',s)
    if m: return (int(m.group(1)),int(m.group(2)),int(m.group(3) or 0),s)
    if s.startswith('第五章导语'): return (5,0,0,s)
    if s.startswith('摘要'): return (0,0,0,s)
    m=re.match(r'附录\s*([A-F])',s)
    if m: return (12,ord(m.group(1)),0,s)
    if s.startswith('中期'): return (20,0,0,s)
    return (30,0,0,s)
def chap_of(r):
    src=r['src']
    if src=='write-ch5' and r['pos'].startswith('第五章导语'): return '第五章导语'
    return None
def short(p, r=None):
    p=re.sub(r'（[^）]*补登[^）]*）','',p).strip()
    if r and chap_of(r): return chap_of(r)
    m=re.match(r'((?:表|图)\s*\d+\.\d+|\d+\.\d+(?:\.\d+)?|附录\s*[A-F](?:\.\d+)?|附录 [A-F] 表 [A-F]\.\d+)',p)
    if m: return m.group(1).replace('附录 ','附录 ')
    if p.startswith('摘要'): return '摘要'
    m=re.match(r'中期(.{0,6}?（[一二三四五六]）|[一二三四五六])',p)
    if m: return '中期'+m.group(1)
    return p[:12]
def idkey(i):
    order={'A':0,'B':1,'C':2,'X':2.5,'D':3,'N':4,'P':5}
    m=re.match(r'(PR15-|[ABCDNX])(\d+)(′?)',i)
    return (order[m.group(1)[0]], int(m.group(2)), m.group(3))
# aggregate positions per id
agg=collections.defaultdict(list)
for r in reg:
    for i in r['ids']:
        s=short(r['pos'],r)
        if s not in agg[i]: agg[i].append(s)
out=[]
w=out.append
w('# 按改完后写的清单（统稿整理版）')
w('')
for l in secs['_head'][1:]:
    if l.startswith('---'): break
    l=l.replace('原版存 `plan/按改完后写的清单.md.bak`，本版按三份批评修订，理由见 `plan/蓝图-修订记录.md`。','原版存 `plan/按改完后写的清单.md.bak`，按三份批评修订的理由见 `plan/蓝图-修订记录.md`；统稿前的版本存 `plan/按改完后写的清单.pre-integrate.md`。')
    l=l.replace('追加到第 6 节','追加到第 1 节 N 档').replace('在第 8 节记下','在第 4 节记下').replace('第 9 节必做项','第 5 节必做项')
    w(l)
nreg=len(reg)
w('统稿整理说明（2026-10-31，全文统稿）：原第 1–6 节的条目表与各章“执笔登记”合并为第 1 节总表，按编号排序（A→B→C〔含 X1〕→D→N→PR15），总表“正文位置”一栏取原条目所列位置与全部执笔登记位置的并集（去重，统稿后按现稿节号核对）；各章执笔登记逐句去重后并为第 2 节“正文断言索引”，按主编号、再按正文位置排序；原第 7–10 节依次改为第 3–6 节，第六章与附录登记中的两条“实验工具”附注并入第 6 节。条目内容（现代码行为与证据、需要的改动）未改；统稿改写的正文措辞已同步到断言栏，统稿补登 3 行。')
w('')
w('---')
w('')
w('## 1 条目总表（按编号排序）')
w('')
tiers=[('A 档：挡路（必须改）',lambda i:i.startswith('A')),('B 档：会出错或误导',lambda i:i.startswith('B')),('C 档：削弱“通用层与业务无关”的说法（含 X1）',lambda i:i[0] in 'CX'),('D 档：决定（不改代码或删除）',lambda i:i.startswith('D')),('N 档：新增登记（按批评与执笔追加）',lambda i:i.startswith('N')),('PR #15 行为（按“已具备”写；前提是冻结版本前合并 PR #15）',lambda i:i.startswith('PR'))]
ids=sorted(master,key=idkey)
cnt=0
for tname,f in tiers:
    sel=[i for i in ids if f(i)]
    if not sel: continue
    w(f'### {tname}')
    w('')
    w('| 编号 | 改完后的行为 | 正文位置（原登记＋执笔登记，统稿核对） | 现代码行为与证据 | 需要的改动与工作量 |')
    w('|---|---|---|---|---|')
    for i in sel:
        m=master[i]
        orig=m['pos']
        otoks=set(short(x.strip()) for x in re.split(r'[、；，]',orig) if x.strip())
        extra=sorted([p for p in agg.get(i,[]) if p not in otoks],key=poskey)
        pos=orig if not extra else (orig+('；' if orig not in ('—','') else '')+'执笔登记另见：'+'、'.join(extra)) if orig not in ('—','') else ('执笔登记：'+'、'.join(extra) if extra else '—')
        nreg_i=sum(1 for r in reg if i in r['ids'])
        if nreg_i: pos+=f'（第 2 节索引 {nreg_i} 句）'
        w(f"| {m['label']} | {m['after']} | {pos} | {m['ev']} | {m['chg']} |")
        cnt+=1
    if tname.startswith('D'):
        w('')
        w('“视为删除”＝正文不写该功能；标“必做”的冻结前必须删（正文或统计依赖），其余可删可不删（删则影响 7.4 通用层行数，冻结前定）；“视为已接入”＝已实现、可声明、有测试，正文照实写适用面。不登记：主控上的任务看板工具，论文不写。')
    if tname.startswith('PR'):
        w('')
        w('不能写进正文的说法（交接文档第三节）：约束从旧格式标签中抽取；工作流回合可读取知识原文的读取工具；上下文重建器是生产路径；本地历史无损。')
    w('')
# index
w('## 2 正文断言索引（按主编号、再按正文位置排序；逐句去重）')
w('')
w('“主编号”取该句所依赖条目中排序最前的一个，“另涉”列出其余条目；“需要的改动”写“见××”时以第 1 节总表为准。来源栏为执笔登记的出处（integrate 为统稿补登）。')
w('')
w('| 主编号 | 另涉 | 正文位置 | 断言（句子开头或要点） | 现代码行为与证据（补充） | 需要的改动 | 来源 |')
w('|---|---|---|---|---|---|---|')
seen=set(); dup=0
def norm(s): return re.sub(r'[\s“”‘’（）()，。、；：…]','',s)
reg_sorted=sorted(reg,key=lambda r:(idkey(sorted(r['ids'],key=idkey)[0]) if r['ids'] else (9,0,''),poskey(r['pos'])))
nidx=0
for r in reg_sorted:
    k=(norm(r['pos']),norm(r['claim']))
    if k in seen: dup+=1; continue
    seen.add(k)
    ids_s=sorted(dict.fromkeys(r['ids']),key=idkey)
    prim=ids_s[0] if ids_s else '—'
    other='、'.join(ids_s[1:]) or '—'
    if '统计受' in r['idtxt']: other=r['idtxt'].replace(prim+'；','')
    w(f"| {prim} | {other} | {r['pos']} | {r['claim']} | {r['ev']} | {r['chg']} | {r['src']} |")
    nidx+=1
w('')
# remaining sections 7-10 renumbered
ren={'## 7 ':'## 3 ','## 8 ':'## 4 ','## 9 ':'## 5 ','## 10 ':'## 6 '}
for s,lines in secs.items():
    for a,b in ren.items():
        if s.startswith(a):
            w(s.replace(a,b,1))
            body=lines
            if a=='## 10 ':
                # drop trailing blank then append notes
                while body and not body[-1].strip(): body=body[:-1]
                for l in body: w(l)
                w('| 实验专用的回合执行：新会话重做、原生结构化输出两个对照条件（“整份重交”可经恢复策略的纠正提示声明施加） | 6.6 输出纠正方式对比；附录 F.5 | 不存在（第六章登记附注） | 冻结后、6.6 实验前 |')
                w('| 字段下沉、上浮变体生成器 | 6.6 字段归位离线检验 | 不存在（第六章登记附注） | 同上 |')
                w('| 不带修订钩子的配电运行绑定变体 | 7.7（4）只用通用原位重执行；附录 F 表 F.1 | 不存在（附录登记附注第 1 条） | 7.7 消融前 |')
                w('| 动作级续跑所需的状态改写（清除嵌套子状态，并停用回合记忆与按会话保存的已完成结果） | 4.9 动作级续跑对照 | 不存在（附录登记附注第 3 条） | 4.9 实验前 |')
                w('| 离线重放时关闭依据校验的开关（作用在重放工具上，不在能力中） | 7.7 核查机制离线注入 | 不存在（附录登记附注第 4 条） | 7.7 前 |')
                w('| 开发框架特性检查脚本 | 附录 F 表 F.3 | 不存在（附录登记附注第 5 条） | 基线搭建时 |')
                w('')
            else:
                for l in body:
                    l=l.replace('第 10 节','第 6 节')
                    w(l)
txt='\n'.join(out)+'\n'
open('plan/按改完后写的清单.md','w',encoding='utf-8').write(txt)
print('master',cnt,'reg',nreg,'index',nidx,'dup',dup)
missing=[i for i in agg if i not in master]
print('ids in reg not in master',missing)
