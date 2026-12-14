# 如何添加一个新的 Capability Pack

本文档是给 Pack 作者的快速上手指南。每个 Pack 只需 **2 个 Python 文件 + 若干 Markdown 提示词**，
无需 YAML、无需编译器，全程纯 Python。

---

## 目录结构

```
manyselves/capabilities/<pack_name>/
├── pack.py          # DurablePack 注册 + 工作流入口（主文件）
├── workflows.py     # 具体工作流函数（可选，拆出以保持 pack.py 简洁）
└── prompts/
    ├── system.md    # 系统提示词
    └── ask_*.md     # 各步骤用户提示词模板（{{变量}} 占位符）
```

---

## 运行时 API 速查

### 导入

```python
from manyselves.runtime.durable import (
    AgentSpec, DurablePack, OutputSpec, Problem, RunContext, ToolSpec,
    durable_flow, rule,
)
```

### 核心类

| 类 / 函数 | 用途 |
|---|---|
| `DurablePack(id, version, description, root_dir, entrypoints, ...)` | Pack 注册信息 |
| `@durable_flow("flow_id", input_model=..., output_model=...)` | 标记异步工作流函数 |
| `@rule("rule_id", text="...", severity="hard")` | 标记检查规则函数 |
| `RunContext` | 工作流执行上下文 |
| `Problem(rule, message, severity="hard", where=None)` | 检查问题 |
| `AgentSpec(id, instructions, ...)` | Agent 配置 |
| `OutputSpec(id, type, label="", description="")` | 输出契约 |
| `ToolSpec(id, fn, input_model=None, output_model=None, ...)` | 工具规格 |

### RunContext 方法

#### 步骤执行

```python
# 同步/异步函数执行（带缓存）
value = await ctx.step("step_name", fn, arg1, arg2, ...)

# LLM 调用（带检查和修正）
result = await ctx.ask(
    "task_id",
    payload,
    agent=AgentSpec(...),
    conversation=conversation_handle,
    prompt="prompts/ask_something.md",
    output_model=OutputModel,
    tools=[tool_spec, ...],
    rules=[rule_fn, ...],           # 检查规则
    fix_rounds=1,                    # 修正轮数
    fix_prompt="prompts/fix.md",    # 修正提示词
)
```

#### 批量处理

```python
# 并行映射（带错误处理）
outcome = await ctx.map(
    "map_name",
    items=[...],
    fn=async_process_fn,
    concurrency=16,
    fork_from=conversation_handle,  # 可选：从 Agent 对话分支
)
# outcome.results: {item_key: result, ...}
# outcome.errors: {item_key: error_msg, ...}

# 并行执行任意异步函数
ns = await ctx.parallel(
    result1=async_fn1(),
    result2=async_fn2(),
)
# ns.result1, ns.result2 → 获取结果
```

#### 对话和输出

```python
# 创建或获取 Agent 对话
handle = ctx.conversation(
    agent=AgentSpec(...) or "agent_id",
    key="conversation_key",
)

# 发布输出（供 UI 展示）
ctx.publish("output_name", value, contract="contract_id")
```

#### 数据访问

```python
# 读取存储值（键不存在时报错）
value = ctx.read("store_key", MyModel)

# 查找存储值（不存在时返回 None）
value = ctx.find("store_key", MyModel)

# 读取 / 保存文件
files = ctx.folder({"file_id": "prompt.md", ...})
ctx.artifacts.write("relative/path.txt", "content")
```

---

## Kit 速查

| Kit 模块 | 常用符号 | 用途 |
|---|---|---|
| `manyselves.kits.grounding` | `Foundation`, `Table`, `Column`, `HandleError`, `format_value`, `strip_slots`, `handle_part` | 底座表读取与句柄解析 |
| `manyselves.kits.review_loop` | `revise_rounds`, `pack_batches` | 多轮审校 + 分批 |
| `manyselves.kits.tabular` | `read_json`, `write_json_atomic`, `add_table_sheet`, `safe_relative` | Excel 生成 + 文件 I/O |
| `manyselves.kits.docx_ooxml` | OOXML 操作 | Word 文档生成 |

### grounding — 底座表读取

```python
from manyselves.kits.grounding import Foundation, Table, Column, format_value, strip_slots

# 读取底座表
foundation = Foundation.load(Path("foundation_dir"))

# 查询数据
rows = foundation.rows("TABLE_NAME", key_col="value")  # 按条件筛选
row = foundation.row("HANDLE.row_id")  # 获取单行
value_dict = foundation.value("HANDLE.row_id.column")  # 获取值及元数据

# 生成表（写底座用）
table = Table(
    name="TB",
    description="表说明",
    key_columns=["id"],
    columns={
        "metric": Column(unit="kW", method="measured"),
    },
)
row_id = table.add([some_id], {"metric": 42.5}, status="CONFIRMED")

# 格式化和清理
text = format_value(123.4, "kW")  # → "123.4kW"
clean = strip_slots(text)  # 移除占位符
```

### review_loop — 多轮审校和分批

```python
from manyselves.kits.review_loop import revise_rounds, pack_batches

# 分批处理（按权重，可选限制数量）
batches = pack_batches(
    items,
    max_units=1000,                      # 每批最大总权重
    weight_fn=lambda item: len(item),    # 权重函数（默认每项=1）
    max_items=10,                        # 可选：最多几项/批
)

# 多轮修正（带早停）
results = await revise_rounds(
    ctx,
    max_rounds=3,
    key_prefix="revise",
    initial_payload=draft,
    ask_fn=async_ask,                    # async (ctx, key, payload) → result
    recheck_fn=async_check,              # async (ctx, key, result) → (ok: bool, next_payload)
)
```

### tabular — 文件 I/O

```python
from manyselves.kits.tabular import read_json, write_json_atomic, add_table_sheet

# 原子写入（写失败时不产生残缺文件）
write_json_atomic(Path("output.json"), {"key": "value"})

# 读取 JSON
data = read_json(Path("input.json"))

# Excel 生成
write_json_atomic(
    "data.json",
    {
        "sheets": [
            add_table_sheet("Sheet1", headers=["col1", "col2"], rows=[[...], ...]),
        ]
    },
)
```

---

## 最小脚手架

### pack.py — 注册信息 (~20 行)

```python
from __future__ import annotations

from pathlib import Path
from manyselves.runtime.durable import DurablePack, durable_flow
from .workflows import run_main

PACK = DurablePack(
    id="my_pack",
    version="0.1.0",
    description="一句话说清楚这个 Pack 做什么",
    root_dir=Path(__file__).parent,
    entrypoints=[
        durable_flow(
            "main",
            input_model=None,
            output_model=None,
        )(run_main),
    ],
)


__all__ = ["PACK"]
```

### workflows.py — 实现 (~50 行最小)

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from manyselves.runtime.durable import RunContext, AgentSpec
from manyselves.kits.tabular import read_json, write_json_atomic
from manyselves.kits.grounding import Foundation
from manyselves.kits.review_loop import pack_batches

_PROMPTS = Path(__file__).parent / "prompts"


def _prompt(name: str, **kw: Any) -> str:
    tpl = (_PROMPTS / name).read_text(encoding="utf-8")
    for k, v in kw.items():
        tpl = tpl.replace("{{" + k + "}}", str(v))
    return tpl


async def run_main(ctx: RunContext) -> dict:
    # 1. 读取输入
    foundation = Foundation.load(Path(ctx.inputs["foundation_dir"]))

    # 2. 分批
    items = foundation.rows("MY_TABLE")
    batches = pack_batches(items, max_units=20, max_items=5)

    # 3. 对每批做 LLM 调用
    all_results = []
    for i, batch in enumerate(batches):
        prompt = _prompt("ask_main.md", items=len(batch))
        result = await ctx.ask(
            f"batch_{i}",
            batch,
            agent="default_agent",
            prompt=prompt,
            conversation=ctx.conversation("default_agent", key="main"),
        )
        all_results.append(result)

    # 4. 写出产物
    out = ctx.artifacts.write("result.json", {"items": all_results})
    ctx.publish("result", {"path": str(out)})
    return {"output": str(out)}
```

---

## 注册点

在 `manyselves/capabilities/__init__.py` 中导入 Pack：

```python
from .my_pack.pack import PACK as my_pack_pack

__all__ = ["my_pack_pack"]
```

---

## 约定

- **提示词模板**放在 `prompts/` 目录，用 `{{变量名}}` 作占位符，Python 侧用 `.replace()` 填充。
- **原子写入**：所有输出文件都用 `write_json_atomic`，避免写一半崩溃留下残缺文件。
- **句柄**：引用底座数据一律用 `Foundation.value(handle)` / `Foundation.rows(table)`，不要硬编码行索引。
- **检查规则**：`@rule` 函数接收草稿、完整输入、运行上下文，返回 `Problem` 列表或字符串列表。
- **轮次上限**：`revise_rounds` 的 `max_rounds` 建议不超过 5，`fix_rounds` 一般为 0 或 1。
- **分批**：`pack_batches` 同时考虑总权重和条数，根据模型上下文和平均 token/项估算参数。

---

## 典型行数预算

| 文件 | 目标行数 |
|---|---|
| `pack.py` | 20–40 行 |
| `workflows.py` | 50–150 行 |
| `prompts/*.md` | 每文件 20–60 行 |
| **合计** | **120–250 行** |

超出此范围通常意味着应该拆分工作流或将重复逻辑下沉到 Kit。
