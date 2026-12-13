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

## 最小脚手架

### `pack.py`

```python
from __future__ import annotations

from manyselves.platform.durable import DurablePack, RunContext
from .workflows import run_main

PACK = DurablePack(
    name="my_pack",
    version="0.1.0",
    description="一句话说清楚这个 Pack 做什么",
)


@PACK.workflow("main")
async def workflow_main(ctx: RunContext) -> dict:
    return await run_main(ctx)
```

### `workflows.py`

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from manyselves.platform.durable import RunContext
from manyselves.kits.tabular import read_json, write_json_atomic
from manyselves.kits.grounding import Foundation
from manyselves.kits.review_loop import revise_rounds, pack_batches

_PROMPTS = Path(__file__).parent / "prompts"


def _prompt(name: str, **kw: Any) -> str:
    tpl = (_PROMPTS / name).read_text(encoding="utf-8")
    for k, v in kw.items():
        tpl = tpl.replace("{{" + k + "}}", str(v))
    return tpl


async def run_main(ctx: RunContext) -> dict:
    # 1. 读取输入
    foundation = Foundation.load(ctx.inputs["foundation_dir"])

    # 2. 分批
    items = foundation.rows("MY_TABLE")
    batches = pack_batches(items, max_units=20)

    # 3. 对每批做多轮审校
    all_results = []
    for i, batch in enumerate(batches):
        results = await revise_rounds(
            ctx,
            max_rounds=3,
            key_prefix=f"batch_{i}",
            initial_payload=batch,
            ask_fn=_ask,
            recheck_fn=_recheck,
        )
        all_results.extend(results[-1])  # 取最终轮结果

    # 4. 写出产物
    out = ctx.outputs["result_json"]
    write_json_atomic(out, {"items": all_results})
    return {"output": str(out)}


async def _ask(ctx: RunContext, key: str, payload: Any) -> Any:
    prompt = _prompt("ask_main.md", items=payload)
    return await ctx.llm(key, prompt)


async def _recheck(ctx: RunContext, key: str, result: Any) -> tuple[bool, Any]:
    # 简单示例：只跑一轮
    return True, result
```

---

## Kit 速查

| Kit 模块 | 常用符号 | 用途 |
|---|---|---|
| `manyselves.kits.tabular` | `add_table_sheet`, `read_json`, `write_json_atomic`, `safe_relative`, `file_sha256` | Excel 生成 + 文件 I/O |
| `manyselves.kits.grounding` | `Foundation`, `Table`, `Column`, `HandleError`, `format_value`, `strip_slots` | 底座表读取与句柄解析 |
| `manyselves.kits.review_loop` | `revise_rounds`, `pack_batches` | 多轮审校 + 分批 |

---

## 约定

- **提示词模板**放在 `prompts/` 目录，用 `{{变量名}}` 作占位符，Python 侧用 `.replace()` 填充。
- **原子写入**：所有输出文件都用 `write_json_atomic`，避免写一半崩溃留下残缺文件。
- **句柄**：引用底座数据一律用 `Foundation.value(handle)` / `Foundation.rows(table)`，不要硬编码行索引。
- **轮次上限**：`revise_rounds` 的 `max_rounds` 建议不超过 5，防止无限循环消耗配额。
- **包大小**：`pack_batches` 的 `max_units` 根据模型上下文窗口和单条平均 token 数估算，留 20% 余量。

---

## 典型行数预算

| 文件 | 目标行数 |
|---|---|
| `pack.py` | 20–40 行 |
| `workflows.py` | 80–180 行 |
| `prompts/*.md` | 每文件 20–60 行 |
| **合计** | **150–300 行** |

超出此范围通常意味着应该拆分工作流或将重复逻辑下沉到 Kit。
