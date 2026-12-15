# Generates fig-2.1 (overall structure) and fig-2.2 (handling of one interaction)
import sys
F="'WenQuanYi Zen Hei','Noto Sans CJK SC',sans-serif"; K="#1a1a1a"; G="#6e6e6e"
class S:
    def __init__(s): s.o=[]
    def box(s,x,y,w,h,fill="#fff",sw=1.3,dash=None,stroke=K,rx=2):
        d=f' stroke-dasharray="{dash}"' if dash else ''
        s.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
    def dia(s,cx,cy,w,h):
        s.o.append(f'<polygon points="{cx},{cy-h/2} {cx+w/2},{cy} {cx},{cy+h/2} {cx-w/2},{cy}" fill="#fff" stroke="{K}" stroke-width="1.3"/>')
    def t(s,x,y,txt,size=13,color=K,anchor="middle",bold=False):
        s.o.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" dominant-baseline="central" font-weight="{"bold" if bold else "normal"}" fill="{color}">{txt}</text>')
    def a(s,d,sw=1.4,dash=None):
        dd=f' stroke-dasharray="{dash}"' if dash else ''
        s.o.append(f'<path d="{d}" fill="none" stroke="{K}" stroke-width="{sw}"{dd} marker-end="url(#ah)" stroke-linejoin="round"/>')
    def line(s,d,sw=1.0,dash=None):
        dd=f' stroke-dasharray="{dash}"' if dash else ''
        s.o.append(f'<path d="{d}" fill="none" stroke="{K}" stroke-width="{sw}"{dd}/>')
    def save(s,name,W,H):
        svg=(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><style>text{{font-family:{F}}}</style>'
             f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9.2" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0.8 L10,5 L0,9.2 z" fill="{K}"/></marker></defs>'
             f'<rect width="100%" height="100%" fill="#fff"/>'+"\n".join(s.o)+'</svg>')
        open(f'_{name}.html','w').write('<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#fff}</style></head><body>'+svg+'</body></html>')
        print(name,W,H)
# ---------- fig 2.1
s=S(); W=950
s.box(20,14,700,128,"#fff",1.1,"6 4","#7a7a7a",6); s.t(36,32,"能力包（随任务变化）",13,"#555","start")
items=["角色及其指令","任务程序","数据模式","规则","领域计算"]; subs=["","（含会话安排）","","",""]
bw=124; gap=10; x0=36
for i,(it,sb) in enumerate(zip(items,subs)):
    x=x0+i*(bw+gap); s.box(x,52,bw,72,"#f3f3f3",1.0)
    if sb: s.t(x+bw/2,78,it,13); s.t(x+bw/2,100,sb,11.5,G)
    else: s.t(x+bw/2,88,it,13)
s.box(770,30,160,38); s.t(850,49,"配电安全评估",13)
s.box(770,88,160,38); s.t(850,107,"能效管理",13)
s.line("M770,49 L720,49",1.0,"4 3"); s.line("M770,107 L720,107",1.0,"4 3")
s.t(850,140,"按同一形式编写",11.5,G)
# interface band
s.box(20,168,910,56,"#fafafa",1.3)
s.t(475,184,"窄接口：凡需要记录、核对或复用的交互都经由以下操作",12.5,K)
s.t(475,206,"程序步骤 · 模型调用（按数据模式交回结果）· 逐项执行 · 并行 · 会话的新建、延续与分叉 · 等待人工输入 · 发布交付结果",12,G)
s.a("M370,142 L370,168"); s.a("M580,224 L580,250"); s.a("M370,250 L370,224")
s.t(392,156,"发起交互",11,G,"start"); s.t(602,238,"返回结果",11,G,"start")
# runtime
s.box(20,250,910,176,"#f6f6f6",1.3); s.t(36,268,"统一运行时（各任务共用）",13,"#555","start")
s.box(44,288,250,112); s.t(169,312,"内核",13.5); s.t(169,338,"依据事件推导运行状态",12); s.t(169,360,"给出下一步动作",12); s.t(169,382,"（不做输入输出）",11.5,G)
s.box(350,288,290,112); s.t(495,312,"执行层",13.5); s.t(495,338,"在指定会话中调用模型，核对与修正",12); s.t(495,360,"执行程序步骤",12); s.t(495,382,"逐项与并行的调度，等待人工输入",12)
s.box(696,288,210,112); s.t(801,312,"运行记录",13.5); s.t(801,338,"全部事件",12); s.t(801,360,"已完成交互的结果",12); s.t(801,382,"（续跑与修改后沿用）",11.5,G)
s.a("M294,330 L350,330"); s.t(322,318,"动作",11,G)
s.a("M350,368 L294,368"); s.t(322,380,"事件",11,G)
s.a("M640,344 L696,344"); s.t(668,332,"写入",11,G)
# external
s.box(300,452,170,38); s.t(385,471,"模型服务",13)
s.box(500,452,190,38); s.t(595,471,"资料与交付文件",13)
s.a("M430,400 L405,452"); s.a("M560,400 L585,452")
s.save("fig-2.1",W,506)
# ---------- fig 2.2
s=S(); W=900
s.box(330,14,240,40); s.t(450,34,"任务程序发起一次交互",13.5)
s.a("M450,54 L450,82")
s.dia(450,122,300,80); s.t(450,114,"运行记录中已有",12.5); s.t(450,134,"可沿用的结果？",12.5)
s.a("M600,122 L690,122"); s.t(645,110,"是",12)
s.box(690,102,180,40); s.t(780,122,"取回记录中的结果",13)
s.a("M450,162 L450,192"); s.t(464,177,"否",12,K,"start")
s.box(110,192,720,340,"#fff",1.1,"6 4","#7a7a7a",6); s.t(126,210,"实际执行",12.5,"#555","start")
s.t(220,226,"程序步骤",12.5,"#555"); s.box(140,240,160,40); s.t(220,260,"直接执行",12.5)
s.t(500,226,"模型调用",12.5,"#555")
s.box(360,240,280,40); s.t(500,260,"组装请求：角色指令、会话历史、本次输入",11.5)
s.a("M500,280 L500,304")
s.box(360,304,280,40); s.t(500,324,"模型按数据模式提交结果",12.5)
s.a("M500,344 L500,368")
s.box(360,368,280,40); s.t(500,388,"依据数据模式与规则核对",12.5)
s.a("M640,388 L684,388"); s.t(662,376,"不通过",10.5,G)
s.box(684,350,138,76,"#f3f3f3",1.0); s.t(753,370,"在原会话中指出",12); s.t(753,390,"问题并要求修正",12); s.t(753,410,"（轮数有上限）",11,G)
s.line("M753,350 L753,324",1.2); s.a("M753,324 L642,324",1.2)
s.a("M500,408 L500,440"); s.t(512,424,"通过",11.5,K,"start")
s.box(360,440,280,40); s.t(500,460,"会话历史随之延续",12.5)
s.line("M220,280 L220,522 L496,522",1.2); s.a("M496,522 L498,522",1.2)
s.a("M500,480 L500,556")
s.box(400,556,200,40); s.t(500,576,"写入运行记录",13)
s.a("M500,596 L500,620")
s.box(400,620,200,40); s.t(500,640,"返回任务程序",13.5)
s.line("M870,122 L884,122 L884,640",1.2); s.a("M884,640 L602,640",1.2)
s.t(450,684,"首次运行、中断后续跑与修改后的执行都经过这一过程",12,G)
s.save("fig-2.2",W,704)
