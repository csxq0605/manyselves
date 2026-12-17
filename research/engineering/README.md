# 工程任务的追加预算与接口验收

[研究判断、历史对照与下一轮设计](../../docs/design-1217/10-工程任务复现与研究取舍.md) · [设计调研索引](../../docs/design-1217/README.md)

本目录提供离线复现入口。可分别重算作者日志、调用三个工程题的评分函数、检查 Verilog 基准环境和运行 ManySelves 接口试验。无需模型凭据。所有命令从 ManySelves 仓库根目录执行，外部仓库放在同级目录。使用全新检出，脚本会核对上游提交号。

## 准备

使用 Python 3.12、uv 和 Git。电路实验另需 Icarus Verilog 12.0，确保 `iverilog` 和 `vvp` 均在 PATH 中。云端使用 Linux x86_64，Icarus 来自 conda-forge 的 `iverilog=12.0=ha738cfc_1`。下列评测会执行指定版本的上游 Python 评分器及 SystemVerilog 仿真。

```bash
uv sync --frozen
git clone https://github.com/AGI4Engineering/EngDesign.git ../EngDesign
git -C ../EngDesign checkout --detach c8ec338cc5f846d792d93728b00c9448111139e5
git clone https://github.com/NVlabs/verilog-eval.git ../verilog-eval
git -C ../verilog-eval checkout --detach c498220d0a52248f8e3fdffe279075215bde2da6
```

## 复算及核对

```bash
d=research/engineering
uv run --frozen python "$d/replay.py" ../EngDesign
uv run --frozen python "$d/replay.py" ../EngDesign --tasks
uv run --frozen python "$d/replay.py" ../EngDesign --exclude KV_03 LX_02
uv run --frozen --with scipy==1.18.1 --with control==0.10.2 python "$d/baselines.py" ../EngDesign
uv run --frozen python "$d/rtl.py" ../verilog-eval --all
uv run --frozen python "$d/probe.py"
uv run --frozen python -m pytest -q "$d/test_evidence.py" tests/runtime/cli_agents
uv run --frozen --with ruff==0.17.8 ruff check "$d"
```

| 对照文件 | 含义 |
|---|---|
| [budget.csv](results/budget.csv) | 每个模型取前 k 轮的累计记录数、生成 token、通过数。仅在有下一条记录的题中分配一次追加，列出可选题数、真实新增、预算、高分优先期望、均匀随机期望与先知上限。各行独立回放，不能沿行累加策略收益。 |
| [tasks.csv](results/tasks.csv) | 41 题各模型首次记录为通过的轮次。NA 表示没有观察到通过。o3 的 XG_08 在第九轮评估异常，未补第十轮。 |
| [program.json](results/program.json) | 手工建模的三个程序基线和一个 PID 反例。直接构造 config 调用 evaluate_llm_response，跳过文本生成和提取。PID 的 prompt_pass 再按题面阈值和单位阶跃稳态误差独立判定。 |
| [rtl.csv](results/rtl.csv) | 参考实现自对照和计时器的四个组合。原测试与延长时限的诊断分行列出。Prob099 预期在标准错误输出端口报错，保留 compile_error。去掉 --all 可只查 146、154、156。 |
| [load.json](results/load.json) | 独立数据通路在两种命令下的错例数、组合后的首拍错例数，以及 ManySelves 对四个组合的选择。 |

[timer.sv](timer.sv) 从此前编程试验中可恢复的控制端与仅获端口说明的数据端源码拼接。变体定义见 [rtl.py](rtl.py)。c1 在第四位同时发 shift_en 与 load，p1 在 load 时直接采入当前位。两者均由程序改一处，用于定位故障。历史其他生成版本未包含在此目录。

[load_probe.sv](load_probe.sv) 从复位开始输入 1101 和四位延时，覆盖 0 至 15，检查开始计数后的第一个值。独立测试改变最后一位的命令组合，集成测试使用真实控制端。两次集成重复仅用来核对确定性。探针不检查完整计数、重叠前缀、运行中复位和应答。它在看到历史错误后设计，不能作为盲测。完整测试另由上游 testbench 执行。

[probe.py](probe.py) 用 run_check 在临时目录执行探针，measure_contributions 评估两个修复的四个组合，revise_plan 选择保留项。约束类型由实验者声明。未调用模型、自动规划或整套报告工作流。
