import re, collections
D="/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis3/"
files=[("front","front/front.md")]+[(f"ch{i}",f"ch/ch{i}.md") for i in range(1,9)]+[("app","appendix/appendix.md")]
terms="""能力包 运行绑定 动作原语 原语 冻结的执行计划 冻结计划 无状态转移内核 无状态内核 执行宿主 映射条目 映射 类型化回合 智能体回合 回合 原会话 增量纠正 原位重跑 前缀回放 首项先行 共享字段前置 注意力预算 工作记忆阈值 历史需求 原子工具交互单元 交接摘要 判断先于成文 判断记录 证据状态 依据编号 槽位 记录中心 正文中心 分视角审查 模块视角 关联视角 忠实性核对 阻断意见 定向返修 改动传播 写作简报 可复用协作模式层 通用层 运行时层 能力层 共享定义库 清单审阅 参数调整 报告咨询 主控智能体 三环 降级 第二个工程场景 第二个场景 用量账本 关键链 活跃时间 可复用前缀份额 回边出口 显式终止 契约可赋值 确定赋值 引用闭包 智能体实例 合并核对方式 项目图谱 资料包 判断组 评估维度 记录键 开新会话 超预算照发 修订钩子 起始输入投影 冻结输入 程序步骤 派发 弃权 过度弃权 问题可定位率 证据就绪性检查 照片识读 契约 能力 实验框架 模型替身 转发代理 声明式中间表示 分层续跑 分层恢复 记录表 缺口 核对清单 共同起点 设计者偏差 效度威胁 智能体—任务—工具一致""".split()
rows=[]
for t in terms:
    tot=0; first=None; per=collections.Counter()
    for k,p in files:
        for i,l in enumerate(open(D+p,encoding="utf-8"),1):
            if k=="front" and i>=11: break
            s=re.sub(r"\[@[^\]]*\]","",l)
            c=s.count(t)
            if c:
                tot+=c; per[k]+=c
                if first is None: first=(k,i)
    rows.append((t,tot,first,dict(per)))
for t,tot,first,per in rows:
    print(f"{t}\t{tot}\t{first}\t{per}")
