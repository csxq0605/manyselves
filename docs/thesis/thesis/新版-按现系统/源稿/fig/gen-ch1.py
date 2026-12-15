# Generates fig-1.1 (chapter structure) as SVG/HTML
F="'WenQuanYi Zen Hei','Noto Sans CJK SC',sans-serif"
K="#1a1a1a"; G="#6e6e6e"
out=[]
def box(x,y,w,h,fill="#fff",sw=1.3,dash=None,stroke=K,rx=2):
    d=f' stroke-dasharray="{dash}"' if dash else ''
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
def text(x,y,s,size=13,bold=False,color=K,anchor="middle"):
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" dominant-baseline="central" font-weight="{"bold" if bold else "normal"}" fill="{color}">{s}</text>')
def arrow(d,sw=1.4,dash=None,color=K):
    dd=f' stroke-dasharray="{dash}"' if dash else ''
    out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{dd} marker-end="url(#ah)" stroke-linejoin="round"/>')
W=950
# ch1
box(365,14,220,40); text(475,34,"第一章 绪论",14.5,True)
arrow("M475,54 L475,80")
# ch2
box(175,80,600,104); text(475,100,"第二章 复杂工程任务的特征与系统总体设计",14,True)
box(215,122,240,46,"#f3f3f3",1.0); text(335,145,"能力包（随任务变化）")
box(495,122,240,46,"#f3f3f3",1.0); text(615,145,"统一运行时（共同执行职责）")
arrow("M475,184 L475,212")
# ch3
box(175,212,600,62); text(475,233,"第三章 以会话为中心的工作流表示与运行时架构",14,True)
text(475,256,"任务以什么形式交给运行时",12,False,G)
arrow("M475,274 L475,304")
# group
box(45,304,860,182,"#fff",1.1,"6 4","#7a7a7a",6)
text(59,321,"以会话安排为依据",12.5,True,"#7a7a7a","start")
xs=[75,345,615]; ws=260
specs=[("第四章",["多智能体协同中的结果核对","与原会话修正"],"结果在被下游使用之前是否可信"),
       ("第五章",["执行状态的演进、恢复","与复用设计"],"中断与修改之后哪些工作仍然可用"),
       ("第六章",["基于会话结构的上下文分配","与编排优化"],"时延与开销由什么决定")]
for x,(t,ls,q) in zip(xs,specs):
    cx=x+ws/2
    box(x,336,ws,94); text(cx,353,t,14,True)
    text(cx,373,ls[0],12.5); text(cx,391,ls[1],12.5)
    text(cx,415,q,11.5,False,G)
# constraint arrow ch4 -> ch6 below boxes
arrow("M205,430 L205,452 L745,452 L745,430",1.0,"4 3")
text(475,468,"核对范围作为优化的约束",11.5)
arrow("M475,486 L475,514")
# ch7
box(25,514,900,118)
qs=[("同一运行时承接两项任务","第二、三章"),("交接的结果是否可信","第四章"),("已完成的工作能否保持","第五章"),("时延与开销能否降低","第六章")]
bw=200; gap=16; x0=(W-(4*bw+3*gap))/2
for i,(q,c) in enumerate(qs):
    x=x0+i*(bw+gap)
    box(x,528,bw,38,"#f3f3f3",1.0); text(x+bw/2,547,q,13)
    text(x+bw/2,580,"检验"+c,11,False,G)
text(475,610,"第七章 工程任务实验与分析",14.5,True)
arrow("M475,632 L475,660")
box(365,660,220,40); text(475,680,"第八章 总结与展望",14.5,True)
H=716
svg=(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><style>text{{font-family:{F}}}</style>'
     f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9.2" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0.8 L10,5 L0,9.2 z" fill="{K}"/></marker></defs>'
     f'<rect width="100%" height="100%" fill="#fff"/>'+"\n".join(out)+'</svg>')
open('_fig-1.1.html','w').write('<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#fff}</style></head><body>'+svg+'</body></html>')
print(W,H)
