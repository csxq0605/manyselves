# 输入盘点与开发诊断

[事先确定的边界](SCOPE.md) · [跨拆分相似度](results/overlap.csv) · [声明求解](linear.py) · [观测与评分隔离](panel.py)

在固定的 3,034 条记录上，每个规模都有一行，六档合计 18,204 个位置。缺失的模型声明仍占一个位置。输入档案逐份核对上游清单。读取、求解与打分分开。本文只有训练和开发结果，留出集的求解记录已生成但未作策略比较。

## 题面重叠

逐字符不同题面 2,591 个，规范化后 2,590 个。三套数据 NL4Opt、NLP4LP、OptiBench 共有 167 个相同题面。此外，仅前两者共有 39 个、仅后两者共有 24 个、仅 NL4Opt 与 OptiBench 共有 17 个。另有 30 个 Text2Opt 模板题面各重复一次。名称不同的基准之间可能重复。

|拆分|记录|有效记录|规范化不同题面|模型提交位置|
|---|---:|---:|---:|---:|
|训练|1,741|1,711|1,711|10,266|
|开发|374|144|144|864|
|留出|919|919|735|5,514|
|隔离的重叠位置|含在前两行|260|260|1,560|

先保留留出，其次开发，最后训练。开发集中 NLP4LP 只剩 12 题，OptMATH Bench 有 132 题。此处得到的调参依据很有限。进一步将数字换为占位符，以英文词、符号和数字占位符为单位，取连续三项的集合，用 Jaccard 相似度排查模板近邻。留出记录与任一训练或开发题的最大相似度达到 0.80 者 2 条，达到 0.50 者 5 条。开发记录对训练记录达到 0.50 者 0 条。该检查不能排除改写题或预训练记忆。后续对留出按同一题面聚类，另列删除高相似度记录后的结果。

## 先检查交接的潜在收益和损害

|独立模型|训练命中 / 1,711|开发命中 / 144|开发可交付数|
|---|---:|---:|---:|
|1.5B|93|9|94|
|3B|259|2|24|
|7B|472|5|46|
|14B|671|10|86|
|32B|735|24|120|
|72B|785|19|113|
|事后任一命中|876|40|不适用|

“可交付”指求解器明确报告最优且数值复核通过，或明确报告不可行。提交的数学声明来自历史记录，求解是本次独立运行，参考答案只用于计算命中。最大规模模型在训练集领先，在开发集则落后于 32B。以 32B 为当前方案、72B 为独立提案，训练集 687 题都中，98 题只有后者中，48 题只有前者中，878 题都错。开发集对应为 10、9、14、111。若一律替换，开发集少命中 5 题。若每次都能识别该留哪一个，开发集可以命中 33 题，但这需要事后标签。研究的关键是在不知道参考答案时，哪些线索能缩小这段差距。

[Wang 等的 Signed Rescue Routing](https://arxiv.org/abs/2609.07786v1) 已经分开建模救回与误伤。[A Unified Approach to Routing and Cascading for LLMs](https://arxiv.org/abs/2410.10347v6) 已经把多个候选的联合价值纳入路由。后续方法必须与这些思想对照。工程问题允许在交接后再对提案进行确定性求解，故还需比较固定的直接替换、程序把关后替换、按采纳规则实际净收益分配复核机会三种做法。未验证前不把差距归为创新成果。

## 数据处理复现

在仓库根目录，另建研究环境，避免改动产品环境。使用 Python 3.12。使用本地检出副本作为输入，不安装上游包、不执行其中的候选脚本。训练和开发集的题号仅用于结果对照。

```bash
git clone https://github.com/ZRay1213/ORSMT.git "$ORSMT"
git -C "$ORSMT" checkout --detach bf2d2768b18acb2b45fc44432ac0028ef04efa8b
uv venv "$RESEARCH_ENV" --python 3.12
uv pip install --python "$RESEARCH_ENV/bin/python" -r research/authority/modeling/requirements.txt pytest
export PATH="$RESEARCH_ENV/bin:$PATH" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -m research.authority.modeling.records "$ORSMT" "$PANEL"
python -m research.authority.modeling.overlap "$ORSMT" "$PANEL/overlap.csv"
python -m pytest -q research/authority/modeling
```
