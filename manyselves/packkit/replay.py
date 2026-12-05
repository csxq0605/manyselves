"""Run a finished Run again, without paying a model: ``replay``, ``why`` and ``compare`` (07 §3, 08 §4).

- ``replay_run``: copies a Run's directory into a scratch workspace and
  executes it again in place with the current code and definitions.  The
  model is replaced by a stand-in that answers nothing (``ModelGuard``);
  a turn the turn memo cannot replay is first looked up in the Run's saved
  conversations (a turn whose prompt, and then whose tool results, are
  exactly as saved is answered as it was then).  The report lists the
  steps and turns taken from records, the turns that would need the model
  and the differences in what the Run delivered (G3).
- ``why``: why a call of a Run's latest version executed or was replayed:
  which part of its key changed since the version before.
- ``compare_runs``: the differences in what two Runs did (G2).
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid5

from manyselves.runtime.agent_memo import canonical_history

_TASK = re.compile(r'<task id="([^"]+)">')


# -- the model stand-in ------------------------------------------------------------------------


@dataclass
class _Transcript:
    """The turns of a Run's saved conversations: task prompt -> what the model did."""

    turns: dict[str, list[tuple[list[dict[str, Any]], dict[str, Any]]]] = field(default_factory=dict)

    @classmethod
    def read(cls, run_dir: Path) -> _Transcript:
        found = cls()
        folder = run_dir / "conversations"
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            try:
                messages = json.loads(path.read_text(encoding="utf-8")).get("messages") or []
            except (OSError, ValueError, AttributeError):
                continue
            for index, message in enumerate(messages):
                content = str(message.get("content") or "")
                if message.get("role") == "user" and _TASK.search(content):
                    found.turns.setdefault(content, []).append(
                        (canonical_history(messages[:index]), _answer_after(messages, index)))
        return found

    def answer(self, prompt: str, before: Sequence[Any]) -> dict[str, Any] | None:
        """How this prompt was answered after this same conversation, or None (not seen, or not one way)."""

        history = canonical_history(before)
        answers = [answer for seen, answer in self.turns.get(prompt, []) if seen == history and answer["submissions"]]
        if not answers:
            return None
        first = answers[0]
        if any(answer != first for answer in answers[1:]):
            return None
        return first


def _answer_after(messages: Sequence[Mapping[str, Any]], start: int) -> dict[str, Any]:
    tools: list[tuple[str, dict[str, Any], str]] = []
    submissions: list[dict[str, Any]] = []
    pending: dict[str, tuple[str, dict[str, Any]]] = {}
    for message in messages[start + 1:]:
        content = str(message.get("content") or "")
        if message.get("role") == "user" and not message.get("is_tool_result") and _TASK.search(content):
            break
        for call in message.get("tool_calls") or ():
            name, arguments = call.get("name"), call.get("arguments") or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    arguments = {}
            if name == "submit_result":
                submissions.append(dict(arguments))
            else:
                pending[str(call.get("id"))] = (str(name), dict(arguments))
        if message.get("is_tool_result") or message.get("role") == "tool":
            called = pending.pop(str(message.get("tool_call_id")), None)
            if called is not None:
                tools.append((called[0], called[1], content))
    return {"tools": tools, "submissions": submissions}


class ReplayModel:
    """Answers a turn only the way the saved conversations show it was answered; asks nothing."""

    def __init__(self, transcript: _Transcript | None = None) -> None:
        self.transcript = transcript or _Transcript()
        self.asked: list[str] = []
        self.from_transcript: list[str] = []
        self.changed_tool_results: list[str] = []

    def loop_builder(self, bus: Any) -> Callable[..., Any]:
        from manyselves.runtime.testing.scripted_loop import ScriptedLoop

        def build(**kwargs: Any) -> Any:
            holder: dict[str, Any] = {}
            loop = ScriptedLoop(bus, lambda message: self.answer(message, holder["loop"].history[:-1]), kwargs)
            holder["loop"] = loop
            return loop

        return build

    def answer(self, message: Any, before: Sequence[Any]) -> tuple[Any, ...]:
        content = str(getattr(message, "content", ""))
        task = _TASK.search(content)
        if task is None:
            return ("say", "")
        answer = self.transcript.answer(content, before)
        if answer is None:
            self.asked.append(task.group(1))
            return ("say", "")
        self.from_transcript.append(task.group(1))
        if not answer["tools"]:
            return ("submit", answer["submissions"])
        expected = [result for _name, _arguments, result in answer["tools"]]

        def submissions(results: list[Any]) -> list[dict[str, Any]]:
            if [_seen(result) for result in results] != [_seen(result) for result in expected]:
                self.changed_tool_results.append(task.group(1))
            return answer["submissions"]

        return ("tools_then_submit", [(name, arguments) for name, arguments, _result in answer["tools"]], submissions)


def _seen(result: Any) -> Any:
    """A tool result as the model saw it, comparable whether it is text or data."""

    if isinstance(result, str):
        try:
            return json.loads(result)
        except ValueError:
            return result.strip()
    try:
        return json.loads(json.dumps(result, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return str(result)


# -- finding the binding ------------------------------------------------------------------------


def _state(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "runtime-state.json"
    if not path.is_file():
        raise SystemExit(f"{run_dir} 不是一个运行目录（没有 runtime-state.json）")
    return json.loads(path.read_text(encoding="utf-8"))


def binding_factory(workflow_id: str) -> Callable[..., Any]:
    """The runtime factory of the capability that has ``workflow_id`` as an entry."""

    from manyselves.capabilities import load_builtin_capability_catalog
    from manyselves.runtime.capability_binding import _resolve_factory

    for loaded in load_builtin_capability_catalog().all():
        if workflow_id in loaded.definition.entrypoints and loaded.definition.runtime:
            return _resolve_factory(loaded.definition.runtime)
    raise SystemExit(f"没有哪个能力以 {workflow_id} 为入口")


class _StandInProvider:
    """The provider of the stand-in model: it sends nothing, so no request is too large for it.

    A turn over the default window (``DEFAULT_CONTEXT_WINDOW``) that the Run's
    model held -- a Run notes it as ``sent_over_budget`` -- is replayed from
    its record like any other; one the records do not answer is asked of the
    stand-in and listed as needing the model.
    """

    context_window = sys.maxsize


async def _again(factory: Callable[..., Any], workspace: Path, run_id: str, model: Any) -> Any:
    from manyselves.config.schema import AgentDefaults
    from manyselves.runtime.loops.bus import MessageBus
    from manyselves.runtime.services import RuntimeServicesView

    from .flowtest import _NAMESPACE, _settle

    bus = MessageBus()
    services = RuntimeServicesView(workspace=workspace, bus=bus, active_provider=_StandInProvider(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)
    try:
        binding = factory(workspace=workspace, services=services, loop_builder=model.loop_builder(bus))
    except TypeError as exc:
        raise SystemExit(f"这个能力的运行绑定不接受替身模型（loop_builder）：{exc}") from exc
    task = asyncio.create_task(bus.process_queue())
    try:
        command = uuid5(_NAMESPACE, f"{run_id}:replay:{binding.current_version(run_id)}")
        await _settle(binding, run_id, lambda: binding.rerun(command, run_id, reason="replay"), {})
        return binding
    finally:
        await binding.close()
        bus.shutdown()
        await task


# -- replay -------------------------------------------------------------------------------------


@dataclass
class ReplayReport:
    run_id: str
    copy: Path
    status: str
    version: int
    replayed_steps: list[str]
    replayed_turns: list[str]
    executed_steps: list[str]
    asked: list[str]
    failed_before: list[str]
    from_transcript: list[str]
    changed_tool_results: list[str]
    differences: list[str]

    @property
    def needs_model(self) -> list[str]:
        """Turns the model would be asked that it was not asked (and answered) before."""

        remaining = list(self.failed_before)
        needed = []
        for task in self.asked:
            if task in remaining:
                remaining.remove(task)
            else:
                needed.append(task)
        return needed + list(self.changed_tool_results)

    def render(self) -> str:
        lines = [
            f"运行 {self.run_id}：在副本 {self.copy} 上重跑为第 {self.version} 版，状态 {self.status}",
            f"  重放的程序步骤 {len(self.replayed_steps)} 个，重新执行的 {len(self.executed_steps)} 个"
            + (f"：{'、'.join(self.executed_steps)}" if self.executed_steps else ""),
            f"  从回合记录重放的模型回合 {len(self.replayed_turns)} 个；从保存的对话照答的 {len(self.from_transcript)} 个",
        ]
        if self.failed_before:
            lines.append(f"  原来就没交结果、会再问一次的回合：{'、'.join(self.failed_before)}")
        if self.changed_tool_results:
            lines.append(f"  工具结果和保存的对话不同（模型会看到不同的内容）：{'、'.join(self.changed_tool_results)}")
        needs = self.needs_model
        lines.append(f"  要调模型的回合：{'、'.join(needs) if needs else '没有'}")
        if self.differences:
            lines.append("  交付和记录的差异：")
            lines.extend(f"    - {item}" for item in self.differences)
        else:
            lines.append("  交付和记录：与原来相同")
        return "\n".join(lines)


def _events(run_dir: Path) -> list[dict[str, Any]]:
    path = run_dir / "workflow-events.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def copy_run(workspace: Path, run_id: str, *, with_runs: Iterable[str] = (), into: Path | None = None) -> Path:
    """A scratch workspace with the Run (and ``with_runs``) and every file of the workspace but the other Runs.

    ``Work`` outside ``Work/runs`` comes too: a Run's frozen inputs may be
    links into the workspace's content store (``Work/content``), and its
    project-level files are read as they were.  Links are copied as links,
    and the store's trusted handles are bound to the copied blobs.
    """

    workspace = Path(workspace)
    target = Path(into) if into is not None else Path(tempfile.mkdtemp(prefix="manyselves-replay-"))

    def copy(folder: Path, into: Path, skip: str) -> None:
        for entry in sorted(folder.iterdir()):
            if entry.name == skip:
                continue
            destination = into / entry.name
            if entry.is_dir() and not entry.is_symlink():
                shutil.copytree(entry, destination, symlinks=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(entry, destination, follow_symlinks=False)

    copy(workspace, target, "Work")
    if (workspace / "Work").is_dir():
        copy(workspace / "Work", target / "Work", "runs")
        _rebind_trusted_handles(target)
    for name in (run_id, *with_runs):
        source = workspace / "Work" / "runs" / name
        if not source.is_dir():
            raise SystemExit(f"{workspace} 里没有运行 {name}")
        shutil.copytree(source, target / "Work" / "runs" / name, symlinks=True)
    return target


def _rebind_trusted_handles(copy: Path) -> None:
    """Bind the copied content store's trusted handles to the copy's own blob files.

    A handle (``ContentAddressedStore.issue_trusted_handle``) names the file
    identity its blob had when it was verified (device, inode, modification
    time), and resolving it checks that identity instead of hashing again; a
    copied blob has a new one.  Each blob of the copy is verified again by
    its full hash before its handle is rewritten, so the trust still rests on
    the content.  Only the scratch copy is touched.
    """

    from manyselves.runtime.artifacts.content_store import ContentAddressedStore

    store = ContentAddressedStore(copy)
    verified = copy / "Work" / "content" / "verified"
    for path in sorted(verified.rglob("*.json")) if verified.is_dir() else ():
        payload = json.loads(path.read_text(encoding="utf-8"))
        blob = store.resolve_blob(Path(payload["relative_path"]), expected_sha256=str(payload["sha256"]))
        stat = blob.stat()
        if stat.st_size != int(payload["size"]):
            raise SystemExit(f"副本里的内容和受信记录大小不同：{payload['relative_path']}")
        payload.update(device=stat.st_dev, inode=stat.st_ino, mtime_ns=stat.st_mtime_ns)
        path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def replay_run(workspace: Path, run_id: str, *, with_runs: Iterable[str] = (), into: Path | None = None,
               transcripts: bool = True, files: Iterable[str] = (),
               factory: Callable[..., Any] | None = None) -> ReplayReport:
    """Execute a copy of the Run again in place without a model (``factory``: its binding, default from the catalog)."""

    from .testing import record_run, same_behaviour

    copy = copy_run(workspace, run_id, with_runs=with_runs, into=into)
    run_dir = copy / "Work" / "runs" / run_id
    workflow_id = _state(run_dir)["workflow_id"]
    before = record_run(copy, run_id, files=files)
    model = ReplayModel(_Transcript.read(run_dir) if transcripts else None)
    binding = asyncio.run(_again(factory or binding_factory(workflow_id), copy, run_id, model))
    version = binding.current_version(run_id)
    after = record_run(copy, run_id, files=files)
    retrieved = [event for event in _events(run_dir)
                 if event.get("kind") == "result.retrieved" and (event.get("data") or {}).get("version") == version]
    steps = [event for event in retrieved if (event.get("data") or {}).get("rule") == "program_step_replay"]
    turns = [event for event in retrieved if (event.get("data") or {}).get("rule") != "program_step_replay"]
    executed = _executed_steps(run_dir)
    return ReplayReport(
        run_id=run_id, copy=copy, status=binding.get_run(run_id)["run"]["status"], version=version,
        replayed_steps=[str(event.get("action_id")) for event in steps],
        replayed_turns=[str(event.get("action_id")) for event in turns],
        executed_steps=executed,
        asked=list(model.asked),
        failed_before=[task for _workflow, task in before.failed_turns],
        from_transcript=list(model.from_transcript),
        changed_tool_results=list(model.changed_tool_results),
        differences=same_behaviour(before, after),
    )


def _executed_steps(run_dir: Path) -> list[str]:
    path = run_dir / "step-memo" / "last-execution.json"
    if not path.is_file():
        return []
    try:
        return [str(task) for task, _seconds in json.loads(path.read_text(encoding="utf-8")).get("steps") or []]
    except (OSError, ValueError):
        return []


# -- why ----------------------------------------------------------------------------------------


def _records(folder: Path) -> list[dict[str, Any]]:
    found = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            found.append(record)
    return found


# How many changed names ``why`` lists before it counts the rest (a revision's base version is many files).
_SHOWN = 5


def _changed(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    names = {"definition": "定义", "code": "代码", "data": "包里的数据文件", "sources": "外部资料",
             "reads": "读的具名条目", "frozen": "冻结输入和外部资料", "journal": "这一处模型的工具调用",
             "system": "智能体说明", "prompt": "任务消息（说明、要求、输入）", "tools": "工具声明",
             "output": "输出结构", "images": "图片", "history": "之前的对话"}
    changed = []
    for key in sorted(set(old) | set(new)):
        if key in ("arguments", "files") and isinstance(old.get(key), Mapping) and isinstance(new.get(key), Mapping):
            # By name: the arguments, or the Run files a step names (``@step(files=...)``).
            names_changed = sorted(name for name in set(old[key]) | set(new[key]) if old[key].get(name) != new[key].get(name))
            if names_changed:
                shown = "、".join(names_changed[:_SHOWN]) + (f" 等 {len(names_changed)} 个" if len(names_changed) > _SHOWN else "")
                changed.append(f"{'参数' if key == 'arguments' else '读的文件'} {shown}")
        elif old.get(key) != new.get(key):
            changed.append("参数" if key == "arguments" else names.get(key, key))
    return changed


def _split_call(call_id: str) -> tuple[str, str | None]:
    found = re.fullmatch(r"(.+)\[([^\]]+)\]", call_id)
    return (found.group(1), found.group(2)) if found else (call_id, None)


def _closest(new: Mapping[str, Any], olds: Sequence[Mapping[str, Any]]) -> list[str] | None:
    """The parts that changed against the most similar earlier record, or None without one."""

    compared = [_changed(old["parts"], new) for old in olds if isinstance(old.get("parts"), Mapping)]
    return min(compared, key=len) if compared else None


def why(workspace: Path, run_id: str, call_id: str) -> str:
    """Why a call (``name`` or ``name[key]``) executed, or was replayed, in the Run's latest version."""

    call, key = _split_call(call_id)
    run_dir = Path(workspace) / "Work" / "runs" / run_id
    events = _events(run_dir)
    versions = sorted((run_dir / "versions").glob("v*/version.json")) if (run_dir / "versions").is_dir() else []
    current = 1 + len(versions)
    reason = json.loads(versions[-1].read_text(encoding="utf-8")).get("reason") if versions else None
    lines = [f"{run_id} 第 {current} 版" + (f"（重跑原因：{reason}）" if reason else "（第一次执行）")]
    mine = [event for event in events if event.get("action_id") == call]
    if not mine:
        lines.append(f"{call_id}：这一版没有执行到它。")
        return "\n".join(lines)
    retrieved = [event for event in mine if event.get("kind") == "result.retrieved"]
    if any(event.get("kind") == "tool.invoked" for event in mine):
        lines.extend(_why_steps(run_dir, call, retrieved, current))
    else:
        lines.extend(_why_turns(run_dir, call, key, mine, retrieved, current))
    return "\n".join(lines)


def _why_turns(run_dir: Path, call: str, key: str | None, mine: list[dict[str, Any]],
               retrieved: list[dict[str, Any]], current: int) -> list[str]:
    invoked = [event for event in mine if event.get("kind") == "agent.invoked"]
    tasks = {(event.get("data") or {}).get("task_id") for event in invoked + retrieved} - {None} or {call}
    conversations: list[str] = list(dict.fromkeys(
        str((event.get("data") or {}).get("conversation_id")) for event in invoked))
    # An item whose turn gave no result has no invocation, only its failure.
    failures = {str((event.get("data") or {}).get("key")): str(event.get("error") or "")
                for event in mine if event.get("kind") == "map.item.failed"}
    for item in failures:
        if not any(conversation.endswith(f":{item}") for conversation in conversations):
            conversations.append(f"(failed):{item}")
    if not conversations and any(event.get("kind") == "action.failed" for event in mine):
        conversations.append("(failed):")
    if key is not None:
        conversations = [item for item in conversations if item.endswith(f":{key}")]
        if not conversations:
            return [f"{call}[{key}]：这一版没有这一项。"]
    replayed = {(event.get("data") or {}).get("conversation_id"): (event.get("data") or {}).get("source_version")
                for event in retrieved}
    records = [record for record in _records(run_dir / "agent-memo") if record.get("task_id") in tasks]
    lines = []
    for conversation in conversations:
        item = conversation.rsplit(":", 1)[-1]
        name = f"{call}[{item}]" if item and (len(conversations) > 1 or key) else call
        if conversation.startswith("(failed):"):
            error = failures.get(item)
            lines.append(f"{name}：模型回合，问了模型，这一版没有完成（没交结果或失败"
                         + (f"：{error}" if error else "") + "）。")
            continue
        if conversation in replayed:
            lines.append(f"{name}：模型回合，从第 {replayed[conversation]} 版的记录重放，没有问模型。")
            continue
        here = [record for record in records if record.get("conversation_id") == conversation]
        new = [record for record in here if record.get("version") == current]
        old = [record for record in here if isinstance(record.get("version"), int) and record["version"] < current]
        if not new:
            lines.append(f"{name}：模型回合，问了模型，这一版没有完成（没交结果或失败）。")
        elif current == 1:
            lines.append(f"{name}：模型回合，第一次执行。")
        elif not old:
            lines.append(f"{name}：模型回合，问了模型；之前的版本没有这一回合的完成记录"
                         "（上次没交结果、没执行到，或记录早于这项功能）。")
        else:
            changed = _closest(new[-1].get("parts") or {}, old)
            lines.append(f"{name}：模型回合，重新问了模型，因为"
                         + (f"它的{'、'.join(changed)}变了。" if changed else "各部分都相同，换了模型。"))
    return lines


def _why_steps(run_dir: Path, call: str, retrieved: list[dict[str, Any]], current: int) -> list[str]:
    lines = []
    if retrieved:
        sources = sorted({str((event.get("data") or {}).get("source_version")) for event in retrieved})
        lines.append(f"{call}：程序步骤，{len(retrieved)} 次从第 {'、'.join(sources)} 版的记录重放，没有执行。")
    pure = [record for folder in sorted((run_dir / "step-memo" / "pure").glob("*")) for record in _records(folder)]
    records = [record for record in [*_records(run_dir / "step-memo"), *pure] if record.get("task") == call]
    new = [record for record in records if record.get("version") == current]
    old = [record for record in records if isinstance(record.get("version"), int) and record["version"] < current]
    executed = _executed_steps(run_dir)
    first = executed[0] if executed else None
    for record in new:
        if current == 1:
            lines.append(f"{call}：程序步骤，第一次执行。")
        elif isinstance(record.get("first_version"), int) and record.get("kind") == "pure":
            lines.append(f"{call}：程序步骤，重新执行了，它的输入与第 {record['first_version']} 版相同，"
                         "那一版的记录不在了或这次要求重新执行。")
        elif isinstance(record.get("first_version"), int):
            lines.append(f"{call}：程序步骤，重新执行了，但它的定义、代码、参数和外部资料与第 {record['first_version']} 版相同；"
                         f"是前面的 {first} 先重新执行了，一个步骤可能读前面步骤写的文件，所以之后的程序步骤都重新执行。")
        else:
            changed = _closest(record.get("parts") or {}, old)
            if changed is None:
                lines.append(f"{call}：程序步骤，重新执行；之前的版本没有它的记录（没执行到它，或记录早于这项功能）。")
            else:
                lines.append(f"{call}：程序步骤，重新执行，因为它的{'、'.join(changed) or '（各部分都相同）'}变了。")
    if not lines:
        lines.append(f"{call}：程序步骤，执行了但没有留下记录（失败了，或结果不是成功）。")
    return lines


# -- compare ------------------------------------------------------------------------------------


def compare_runs(workspace: Path, first: str, second: str, *, other_workspace: Path | None = None,
                 renamed: Mapping[str, str] | None = None, files: Iterable[str] = ()) -> list[str]:
    from .testing import record_run, same_behaviour

    old = record_run(Path(workspace), first, files=files)
    new = record_run(Path(other_workspace or workspace), second, files=files)
    return same_behaviour(old, new, renamed=renamed)


__all__ = ["ReplayModel", "ReplayReport", "binding_factory", "compare_runs", "copy_run", "replay_run", "why"]
