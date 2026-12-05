"""Pack -> definitions -> plans.

``build(pack)`` traces every entry flow, lowers the traces to workflows,
generates the agent, task, Tool, contract, output and interaction
definitions, registers them (with the standard library and, during a
migration, the old YAML definitions) and compiles every entry with the
existing ``WorkflowCompiler``: every kernel check applies, its errors are
reported at the line of the pack that wrote the action (PK030).
"""

from __future__ import annotations

import ast
import inspect
import re
import sys
import textwrap
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from manyselves.kernel.definitions import (
    AgentDefinition,
    CapabilityDefinition,
    ContractDefinition,
    DefinitionKind,
    DefinitionRegistry,
    InteractionDefinition,
    OutputDefinition,
    TaskDefinition,
    ToolDefinition,
    WorkflowDefinition,
    load_capability,
    load_definition,
)
from manyselves.kernel.definitions.registry import (
    DefinitionReferenceError,
    DuplicateDefinitionError,
)
from manyselves.kernel.executors import build_builtin_executor_registry
from manyselves.kernel.workflow import ResolvedPlan, WorkflowCompiler
from manyselves.kernel.workflow.compiler import CompilerError

from ..declared import ID, Declared, missing
from ..errors import Diagnostic, PackDefinitionError, Site, TraceError, caller_site, site_of
from ..flow import Flow
from ..model import ModelStep
from ..pack import Agent, Choice, Interaction, Output, Pack
from ..rules import CheckReport, FixRequest, Rule
from ..step import Step
from ..tool import Tool
from ..types import Checked, LegacySchema, Stored, is_legacy
from .contracts import ContractBook
from .lower import flatten, read_variables
from .prompts import Prompt, read_prompt
from .sourcemap import SourceMap
from .trace import _TRACE, CallRecord, WorkflowTrace, _is_model, compatible

PACKKIT_ROOT = Path(__file__).resolve().parents[1]
DEFINITIONS_ROOT = PACKKIT_ROOT.parent / "definitions"
DEFAULT_FIX_PROMPT = PACKKIT_ROOT / "prompts" / "fix.md"
_KIND_DIRS = (
    ("agents", DefinitionKind.AGENT), ("workflows", DefinitionKind.WORKFLOW), ("tasks", DefinitionKind.TASK),
    ("contracts", DefinitionKind.CONTRACT), ("tools", DefinitionKind.TOOL), ("recovery", DefinitionKind.RECOVERY),
    ("interactions", DefinitionKind.INTERACTION), ("outputs", DefinitionKind.OUTPUT),
)


@dataclass
class ModelSpec:
    step: ModelStep
    task_id: str
    agent: str
    output: Any
    single_input: bool
    recovery: str | None
    legacy: bool


@dataclass
class CompiledPack:
    pack: Pack
    capability: CapabilityDefinition
    registry: DefinitionRegistry
    plans: dict[str, ResolvedPlan]
    sourcemap: SourceMap
    diagnostics: list[Diagnostic]
    workflows: dict[str, WorkflowTrace]
    actions: dict[str, list[dict[str, Any]]]
    steps: dict[str, Step]
    tools: dict[str, Tool]
    models: dict[str, ModelStep]
    choices: dict[str, str]
    method_maps: dict[str, dict[str, Any]] = field(default_factory=dict)
    generated: list[Any] = field(default_factory=list)

    def definitions_json(self) -> list[dict[str, Any]]:
        """Every generated definition, for the determinism check (PK029)."""

        return [definition.model_dump(mode="json", by_alias=True) for definition in self.registry.all()]


class Tracer:
    def __init__(self, pack: Pack, base: DefinitionRegistry, contracts: ContractBook,
                 strategies: dict[str, str]) -> None:
        self.pack = pack
        self.base = base
        self.contracts = contracts
        self.strategies = strategies
        self.prefix = f"{pack.id}/"
        self.workflows: dict[str, WorkflowTrace] = {}
        self.subflows: dict[int, str] = {}
        # Flows the YAML calls by id (``LegacyYaml.called``, ``Pack.named_flows``): parameters read where the YAML
        # puts them (``called``).
        self.called_flows: set[int] = set()
        self.stack: list[Declared] = []
        self.specs: dict[str, ModelSpec] = {}
        self.rounds: dict[str, str] = {}
        self.used_objects: dict[int, Any] = {}
        self.step_results: dict[str, list[tuple[WorkflowTrace, str]]] = {}
        self.choices: dict[str, str] = {}
        self.agents: dict[str, Agent] = {agent.id: agent for agent in pack.agents}

    # bookkeeping ---------------------------------------------------------------
    def used(self, obj: Any) -> None:
        if id(obj) in self.used_objects:
            return
        self.used_objects[id(obj)] = obj
        if isinstance(obj, ModelStep):
            for item in (*obj.tools, *obj.rules):
                self.used(item)
            if obj.agent is not None:
                self.used(obj.agent)

    def by_kind(self, kind: type) -> list[Any]:
        return [obj for obj in self.used_objects.values() if isinstance(obj, kind)]

    def workflow_id(self, name: str) -> str:
        return f"{self.prefix}{name}"

    def add_workflow(self, trace: WorkflowTrace) -> None:
        if trace.id in self.workflows:
            raise PackDefinitionError("PK003", f"workflow id {trace.id} 重复", trace.flow.site if trace.flow else None)
        self.workflows[trace.id] = trace

    def enter(self, flow: Flow) -> None:
        if any(item is flow for item in self.stack):
            chain = " -> ".join(item.id for item in (*self.stack, flow))
            raise PackDefinitionError("PK024", f"流程递归调用：{chain}", caller_site(), "内核不允许子流程递归；改成 repeat 或拆开。")
        self.stack.append(flow)

    def leave(self, flow: Flow) -> None:
        self.stack.pop()

    def agent_id(self, agent: Agent | str) -> str:
        if isinstance(agent, Agent):
            self.used(agent)
            self.agents.setdefault(agent.id, agent)
            return agent.id
        if isinstance(agent, str) and (agent in self.agents or self.base.get(DefinitionKind.AGENT, agent)):
            return agent
        raise TraceError("PK011", f"没有这个智能体：{agent!r}", None)

    def choice(self, choice: Choice) -> str:
        selected = self.strategies.get(choice.id, choice.default)
        if selected not in choice.options:
            raise PackDefinitionError("PK033", f"选择点 {choice.id} 没有选项 {selected}", choice.site,
                                      f"可选：{'、'.join(choice.options)}")
        first = next(iter(choice.options.values()))
        for name, option in choice.options.items():
            if list(option.params.items()) != list(first.params.items()) or option.returns != first.returns:
                raise PackDefinitionError("PK033", f"选择点 {choice.id} 的选项 {name} 和 {first.id} 的参数或返回类型不同",
                                          option.site, "同一选择点的各个流程要能互换：参数名、类型和返回类型都一样。")
        self.choices[choice.id] = selected
        return selected

    # model steps ---------------------------------------------------------------
    def model_spec(self, step: ModelStep) -> ModelSpec:
        if step.id in self.specs:
            if self.specs[step.id].step is not step:
                raise PackDefinitionError("PK003", f"两个模型步骤的 id 都是 {step.id}", step.site)
            return self.specs[step.id]
        params = step.params
        for name, annotation in params.items():
            if isinstance(annotation, type) and issubclass(annotation, Stored):
                raise PackDefinitionError("PK031", f"模型步骤 {step.id} 的参数 {name} 是 Stored 类型", step.site,
                                          "模型要看的东西先由程序步骤整理成小的请求。")
        if step.task is not None:
            task = self.base.get(DefinitionKind.TASK, step.task.id)
            if not isinstance(task, TaskDefinition):
                raise PackDefinitionError("PK030", f"旧任务 {step.task.id} 不在旧 YAML 定义里", step.site)
            returns = step.returns
            output = LegacySchema(task.output_contract) if missing(returns) or returns is Any else returns
            spec = ModelSpec(step, task.id, task.agent, output, len(params) == 1, task.recovery, True)
        else:
            returns = step.returns
            if missing(returns) or not _is_model(returns):
                raise PackDefinitionError("PK025", f"模型步骤 {step.id} 的输出类型要是模块级的 BaseModel 子类", step.site,
                                          "模型交的东西要有字段说明，结构化提交纠正才能用 Pydantic 报错。")
            agent = self.agent_id(step.agent)  # type: ignore[arg-type]
            only = next(iter(params.values())) if len(params) == 1 else None
            single = only is not None and (_is_model(only) or is_legacy(only))
            recovery = step.recovery or self.pack.recovery
            if recovery and self.base.get(DefinitionKind.RECOVERY, recovery) is None:
                recovery = None
            spec = ModelSpec(step, step.id, agent, returns, single, recovery, False)
            self._check_rules(step, returns)
        self.specs[step.id] = spec
        return spec

    def _check_rules(self, step: ModelStep, output: Any) -> None:
        for item in step.rules:
            if not compatible(output, item.value_type):
                raise PackDefinitionError("PK007", f"规则 {item.id} 查的是 {item.value_type}，{step.id} 交的是 {output}",
                                          item.site)
        if step.fix_output is not None and step.fix_output is not output and step.apply_fix is None:
            raise PackDefinitionError("PK016", f"{step.id} 的 fix_output 和输出类型不同，要给 apply_fix", step.site)
        if step.fix_rounds:
            if step.fix_rounds > 3 or step.fix_rounds < 0:
                raise PackDefinitionError("PK017", f"{step.id} 的 fix_rounds 是 {step.fix_rounds}，最多 3", step.site,
                                          "多了说明组织方式有问题，应该拆步骤，而不是加轮次。")
            if not any(item.severity == "hard" for item in step.rules):
                raise PackDefinitionError("PK017", f"{step.id} 要修 {step.fix_rounds} 轮，但没有硬规则", step.site)
            if step.fix_prompt and not (self.pack.root / step.fix_prompt).is_file():
                raise PackDefinitionError("PK017", f"{step.id} 的修文文件不存在：{step.fix_prompt}", step.site)
        elif step.fix_prompt or step.fix_output is not None:
            raise PackDefinitionError("PK017", f"{step.id} 写了修的设置，但 fix_rounds 是 0", step.site)

    def round_workflow(self, step: ModelStep, spec: ModelSpec) -> str:
        if step.id in self.rounds:
            return self.rounds[step.id]
        workflow_id = self.workflow_id(f"{step.id}--round")
        trace = WorkflowTrace(self, workflow_id, stage=f"{step.id}--round", kind="round")
        trace.description = f"one round of fixing {step.id}: fix, apply, check again"
        for name in ("item", "conversation", "draft", "input", "round"):
            trace.declare(name, Any, state=True)
        token = _TRACE.set(trace)
        try:
            site = step.site
            trace._use_task(f"{step.id}--fix", spec.recovery)
            trace.emit({"id": "fix", "kind": "invoke_agent", "agent": spec.agent, "task": f"{step.id}--fix",
                        "conversation_variable": "conversation", "input_variable": "item",
                        "output_variable": "patch"}, site=site)
            if step.apply_fix is not None:
                trace.emit({"id": "apply", "kind": "invoke_tool", "tool": f"{step.id}--apply",
                            "input_variables": {"draft": "draft", "patch": "patch"}, "output_variable": "merged"},
                           site=site)
            else:
                trace.emit({"id": "apply", "kind": "set_variable", "variable": "merged", "value_variable": "patch"},
                           site=site)
            trace.emit({"id": "check", "kind": "invoke_tool", "tool": f"{step.id}--check",
                        "input_variables": {"value": "merged", "input": "input", "round": "round",
                                            "conversation": "conversation"},
                        "output_variable": "check"}, site=site)
            trace.emit({"id": "result", "kind": "set_variable", "variable": "result",
                        "value_variables": {"value": "merged", "check": "check"}}, site=site)
            trace.emit({"id": "finish", "kind": "end_workflow", "output_variable": "result", "output_name": "result"},
                       site=site)
        finally:
            _TRACE.reset(token)
        self.add_workflow(trace)
        self.rounds[step.id] = workflow_id
        return workflow_id

    # flows ---------------------------------------------------------------------
    def entry(self, flow: Flow) -> WorkflowTrace:
        run_variables = flow.run_variables
        params = {name: annotation for name, annotation in flow.params.items() if name not in run_variables}
        only = next(iter(params.values()), None)
        # Migration phase M keeps an entry's existing request contract (LegacySchema).
        if len(params) != 1 or not (_is_model(only) or is_legacy(only)):
            raise PackDefinitionError("PK023", f"入口流程 {flow.id} 要恰好一个参数，类型是 BaseModel（启动请求）", flow.site,
                                      "迁移期沿用旧的请求契约时写 LegacySchema(\"契约 id\")；"
                                      "运行变量写成默认 None 的仅限关键字参数（* 之后）。")
        defaults = flow.defaults()
        for name in run_variables:
            if name not in defaults or defaults[name] is not None:
                raise PackDefinitionError("PK023", f"入口流程 {flow.id} 的运行变量 {name} 要默认 None", flow.site,
                                          "运行变量只由 Pack.rerun 给值；开始时都是 None。")
        trace = WorkflowTrace(self, flow.id, stage=flow.id, kind="entry", flow=flow)
        (name, annotation), = params.items()
        trace.input_variable = flow.input_variable or name
        trace.input_type = annotation
        trace.output_type = None if missing(flow.returns) else flow.returns
        trace.run_variables = list(run_variables)
        ref = trace.declare(trace.input_variable, annotation)
        refs = {variable: trace.declare(variable, annotation_, state=True)
                for variable, annotation_ in run_variables.items()}
        self._run(trace, flow, {name: ref, **refs})
        return trace

    def called(self, flow: Flow) -> WorkflowTrace:
        """A flow the YAML calls by id (``LegacyYaml.called``), its parameters where the YAML puts them.

        One parameter with an ``input_variable`` is read as an entry's request is; otherwise each
        parameter is a variable of its own name: a YAML map's item workflow reads ``item`` and the
        key its map names (``item_key``), a subworkflow the variables its caller passes.
        """

        if len(flow.params) == 1 and flow.input_variable:
            return self.entry(flow)
        trace = WorkflowTrace(self, flow.id, stage=flow.id, kind="called", flow=flow)
        trace.output_type = None if missing(flow.returns) else flow.returns
        refs = {name: trace.declare(name, annotation, state=True) for name, annotation in flow.params.items()}
        self._run(trace, flow, refs)
        return trace

    def subflow(self, flow: Flow, *, stage: str) -> str:
        key = id(flow)
        if any(item is flow for item in self.stack):
            self.enter(flow)  # raises PK024
        if key in self.subflows:
            return self.subflows[key]
        workflow_id = self.workflow_id(flow.id)
        self.subflows[key] = workflow_id
        trace = WorkflowTrace(self, workflow_id, stage=stage, kind="subflow", flow=flow)
        trace.output_type = None if missing(flow.returns) else flow.returns
        refs = {name: trace.declare(name, annotation, state=True) for name, annotation in flow.params.items()}
        self._run(trace, flow, refs)
        return workflow_id

    def _run(self, trace: WorkflowTrace, flow: Flow, refs: dict[str, Any]) -> None:
        token = _TRACE.set(trace)
        self.enter(flow)
        try:
            result = flow.fn(**refs)
            trace.finish(result, flow.site)
        finally:
            self.leave(flow)
            _TRACE.reset(token)
        self.add_workflow(trace)


# -- building -----------------------------------------------------------------------------


def _library(registry: DefinitionRegistry, name: str) -> None:
    root = DEFINITIONS_ROOT / name
    if not root.is_dir():
        raise PackDefinitionError("PK030", f"定义库不存在：{name}", None)
    for directory, kind in _KIND_DIRS:
        location = root / directory
        if not location.is_dir():
            continue
        for path in sorted(location.iterdir()):
            if path.suffix.lower() in {".yaml", ".yml", ".json", ".md"}:
                _register(registry, load_definition(path, expected_kind=kind))


def _register(registry: DefinitionRegistry, definition: Any) -> None:
    existing = registry.get(definition.kind, definition.id)
    if existing is not None:
        if existing.model_dump(mode="json") == definition.model_dump(mode="json"):
            return
        raise PackDefinitionError("PK003", f"定义 {definition.kind}:{definition.id} 重复", None)
    registry.register(definition)


def _base_registry(pack: Pack) -> tuple[DefinitionRegistry, set[str]]:
    """The library and legacy definitions the generated ones join."""

    registry = DefinitionRegistry()
    for name in pack.libraries:
        _library(registry, name)
    legacy_entries: set[str] = set()
    if pack.legacy is not None:
        path = pack.root / pack.legacy.capability_file
        legacy, legacy_registry = load_capability(path)
        legacy_entries = set(pack.legacy.entrypoints or legacy.entrypoints)
        for definition in legacy_registry.all():
            if isinstance(definition, CapabilityDefinition):
                continue
            _register(registry, definition)
    return registry, legacy_entries


def _read_agent(pack: Pack, agent: Agent) -> tuple[str, str]:
    path = pack.root / agent.instructions
    if not path.is_file():
        raise PackDefinitionError("PK026", f"智能体 {agent.id} 的说明文件不存在：{agent.instructions}", agent.site)
    text = path.read_text(encoding="utf-8")
    description = ""
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        import yaml

        end = next((index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
        if end is None:
            raise PackDefinitionError("PK026", f"{agent.instructions} 的 frontmatter 没有结束", agent.site)
        data = yaml.safe_load("\n".join(lines[1:end])) or {}
        written = sorted({"tools", "accepts", "produces"} & set(data))
        if written:
            raise PackDefinitionError("PK026", f"{agent.instructions} 手写了 {'、'.join(written)}", Site(str(path), 1),
                                      "tools / accepts / produces 由编译器按用到这个智能体的模型步骤填；frontmatter 只留 description。")
        description = str(data.get("description") or "")
        text = "\n".join(lines[end + 1 :])
    body = text.strip()
    return description or body.splitlines()[0].lstrip("# ").strip(), body


def _writes_outside(step: Step) -> bool:
    """A step writes something besides its result: legacy files, or deliverables."""

    if step.legacy_files:
        return True
    try:
        source = textwrap.dedent(inspect.getsource(step.fn))
    except (OSError, TypeError):
        return True
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in {"artifacts", "legacy"}:
            if isinstance(node.value, ast.Name) and node.value.id == "ctx":
                return True
    return False


def _pack_modules(pack: Pack) -> list[Any]:
    package = pack.module.rsplit(".", 1)[0] if "." in pack.module else pack.module
    return [module for name, module in sorted(sys.modules.items())
            if module is not None and (name == package or name.startswith(package + "."))]


def build(pack: Pack, *, strict: bool = False, strategies: dict[str, str] | None = None) -> CompiledPack:
    diagnostics: list[Diagnostic] = []
    if not ID.match(pack.id):
        raise PackDefinitionError("PK003", f"包 id {pack.id} 不合格式（小写字母、数字、连字符）", None)
    base, legacy_entries = _base_registry(pack)
    existing_contracts = {definition.id for definition in base.all(DefinitionKind.CONTRACT)}
    contracts = ContractBook(pack.version, existing=existing_contracts)
    chosen = {**dict(pack.strategies), **(strategies or {})}
    tracer = Tracer(pack, base, contracts, chosen)

    # Flows the YAML still calls by id, and those kept under their own id: one workflow each under that id,
    # whoever calls it.
    called = [*(pack.legacy.called if pack.legacy is not None else ()), *pack.named_flows]
    for flow in called:
        if not isinstance(flow, Flow):
            raise PackDefinitionError("PK023", f"LegacyYaml.called / Pack.named_flows 里的 {flow!r} 不是 @flow", None)
        tracer.subflows[id(flow)] = flow.id
        tracer.called_flows.add(id(flow))
    entries: list[str] = []
    for flow in [*pack.entrypoints, *called]:
        if not isinstance(flow, Flow):
            raise PackDefinitionError("PK023", f"Pack.entrypoints 里的 {flow!r} 不是 @flow", None)
        if not ID.match(flow.id):
            raise PackDefinitionError("PK003", f"流程 id {flow.id} 不合格式", flow.site)
        tracer.used(flow)
        if any(item is flow for item in called):
            tracer.called(flow)
        else:
            tracer.entry(flow)
            entries.append(flow.id)

    sourcemap = SourceMap()
    actions: dict[str, list[dict[str, Any]]] = {}
    stage_of: dict[str, dict[str, str]] = {}
    for workflow_id, trace in tracer.workflows.items():
        flat, sites, stages = flatten(trace)
        actions[workflow_id] = flat
        stage_of[workflow_id] = stages
        for action_id, site in sites.items():
            sourcemap.actions[(workflow_id, action_id)] = site

    registry = DefinitionRegistry()
    capability = CapabilityDefinition(
        id=pack.id, version=pack.version, description=pack.description,
        agents="(packkit)", workflows="(packkit)", tasks="(packkit)", contracts="(packkit)", tools="(packkit)",
        entrypoints=[*entries, *sorted(legacy_entries - set(entries))],
        runtime=_runtime_reference(pack),
    )
    registry.register(capability)
    for definition in base.all():
        if isinstance(definition, AgentDefinition):
            continue
        registry.register(definition)

    steps = {obj.id: obj for obj in tracer.by_kind(Step)}
    tools = {obj.id: obj for obj in tracer.by_kind(Tool)}
    models = {spec.step.id: spec.step for spec in tracer.specs.values()}
    _check_unique_ids(tracer)
    generated: list[Any] = []
    agent_use: dict[str, dict[str, list[str]]] = {}

    def use(agent: str, field_name: str, value: str) -> None:
        bucket = agent_use.setdefault(agent, {"tools": [], "accepts": [], "produces": []})[field_name]
        if value not in bucket:
            bucket.append(value)

    for tool in tools.values():
        generated.append(_tool_definition(pack, tool, contracts))
    for step in steps.values():
        generated.append(_step_definition(pack, step, contracts))
    for spec in tracer.specs.values():
        if spec.legacy:
            continue
        step = spec.step
        input_contract = _model_input(step, spec, contracts)
        output_contract = contracts.of(spec.output, step.site)
        prompt = read_prompt(pack.root / step.prompt, step.rules, owner=step.id, site=step.site)  # type: ignore[operator]
        generated.append(_task(pack, step, spec, prompt, step.id, input_contract, output_contract))
        use(spec.agent, "accepts", input_contract)
        use(spec.agent, "produces", output_contract)
        for tool in step.tools:
            use(spec.agent, "tools", tool.id)
        if step.rules:
            generated.extend(_rule_tools(pack, step, spec, contracts))
            sourcemap.definitions[(DefinitionKind.TOOL.value, f"{step.id}--check")] = step.site
            if step.fix_rounds:
                fix_path = pack.root / step.fix_prompt if step.fix_prompt else DEFAULT_FIX_PROMPT
                fix_prompt = read_prompt(fix_path, (), owner=f"{step.id}--fix", site=step.site)
                fix_input = contracts.of(FixRequest, step.site)
                fix_output = contracts.of(step.fix_output or spec.output, step.site)
                generated.append(_task(pack, step, spec, fix_prompt, f"{step.id}--fix", fix_input, fix_output,
                                       needs_history=True, tool_budget="tool_budget" if step.tools else None))
                use(spec.agent, "accepts", fix_input)
                use(spec.agent, "produces", fix_output)
    for output in tracer.by_kind(Output):
        generated.append(OutputDefinition(
            id=output.id, version=pack.version, description=output.description or output.label,
            output_type=output.kind, contract=contracts.of(output.type, output.site) if output.type is not None else None,
            label=output.label))
        sourcemap.definitions[(DefinitionKind.OUTPUT.value, output.id)] = output.site
    for interaction in tracer.by_kind(Interaction):
        generated.append(InteractionDefinition(
            id=interaction.id, version=pack.version, description=interaction.description or interaction.title,
            interaction_type=interaction.kind, input_contract=contracts.of(interaction.type, interaction.site),
            title=interaction.title, submit_label=interaction.submit_label))
        sourcemap.definitions[(DefinitionKind.INTERACTION.value, interaction.id)] = interaction.site
    for workflow_id, trace in tracer.workflows.items():
        generated.append(_workflow(pack, trace, actions[workflow_id], contracts))
        if trace.flow is not None:
            sourcemap.definitions[(DefinitionKind.WORKFLOW.value, workflow_id)] = trace.flow.site
    for agent_id in sorted(set(agent_use) | {agent.id for agent in tracer.by_kind(Agent)}):
        generated.append(_agent(pack, tracer, base, agent_id, agent_use.get(agent_id, {})))
    for agent in base.all(DefinitionKind.AGENT):
        if agent.id not in agent_use and not any(item.id == agent.id for item in tracer.by_kind(Agent)):
            generated.append(agent)
    for definition in contracts.definitions.values():
        generated.append(definition)
    for definition in generated:
        try:
            registry.register(definition)
        except DuplicateDefinitionError as exc:
            raise PackDefinitionError("PK003", f"定义重复：{definition.kind}:{definition.id}（新旧写法不共用 id）",
                                      sourcemap.definitions.get((str(definition.kind), definition.id))) from exc
    for obj in (*steps.values(), *tools.values(), *models.values()):
        kind = DefinitionKind.TASK if isinstance(obj, ModelStep) else DefinitionKind.TOOL
        sourcemap.definitions[(kind.value, obj.id)] = obj.site
    try:
        registry.validate_references()
    except DefinitionReferenceError as exc:
        raise _kernel_error(exc, sourcemap) from exc

    compiler = WorkflowCompiler(build_builtin_executor_registry())
    plans: dict[str, ResolvedPlan] = {}
    for entry in entries:
        workflow = registry.require(DefinitionKind.WORKFLOW, entry)
        try:
            plans[entry] = compiler.compile(workflow, registry)  # type: ignore[arg-type]
        except (CompilerError, DefinitionReferenceError, ValidationError, ValueError) as exc:
            raise _kernel_error(exc, sourcemap) from exc

    diagnostics.extend(_warnings(pack, tracer, actions))
    if strict and any(item.level == "error" for item in diagnostics):
        raise PackDefinitionError.many([item for item in diagnostics if item.level == "error"])
    compiled = CompiledPack(
        pack=pack, capability=capability, registry=registry, plans=plans, sourcemap=sourcemap,
        diagnostics=diagnostics, workflows=tracer.workflows, actions=actions, steps=steps, tools=tools,
        models=models, choices=dict(tracer.choices), generated=generated,
    )
    from .method_map import method_maps

    compiled.method_maps = method_maps(compiled, stage_of)
    return compiled


def _runtime_reference(pack: Pack) -> str:
    if pack.runtime:
        return pack.runtime
    module = sys.modules.get(pack.module)
    attribute = "PACK"
    if module is not None:
        for name, value in vars(module).items():
            if value is pack:
                attribute = name
                break
    return f"{pack.module}:{attribute}"


def _check_unique_ids(tracer: Tracer) -> None:
    seen: dict[str, Any] = {}
    for obj in tracer.used_objects.values():
        if not isinstance(obj, (Step, Tool, ModelStep)):
            continue
        if not ID.match(obj.id):
            raise PackDefinitionError("PK003", f"id {obj.id} 不合格式（小写字母、数字、连字符）", obj.site)
        previous = seen.get(obj.id)
        if previous is not None and previous is not obj and not (
            isinstance(previous, ModelStep) and isinstance(obj, ModelStep) and previous.task_id == obj.task_id
        ):
            raise PackDefinitionError("PK003", f"id {obj.id} 在包里重复（另一处：{previous.site}）", obj.site)
        seen[obj.id] = obj
    rules: dict[str, Rule] = {}
    for item in tracer.by_kind(Rule):
        if item.id in rules and rules[item.id] is not item:
            raise PackDefinitionError("PK005", f"规则编号 {item.id} 重复（另一处：{rules[item.id].site}）", item.site)
        rules[item.id] = item
    publishers: dict[str, str] = {}
    for step in tracer.by_kind(Step):
        if step.publishes:
            if step.publishes in publishers:
                raise PackDefinitionError("PK020", f"{step.id} 和 {publishers[step.publishes]} 都发布 {step.publishes}", step.site)
            publishers[step.publishes] = step.id
    for obj in (*tracer.by_kind(Step), *tracer.by_kind(Tool), *tracer.by_kind(ModelStep)):
        for name in obj.reads:
            if name not in publishers:
                raise PackDefinitionError("PK020", f"{obj.id} 读 {name}，但没有步骤发布它", obj.site,
                                          "在产生它的 @step 上写 publishes=\"...\"。")


def _tool_definition(pack: Pack, tool: Tool, contracts: ContractBook) -> ToolDefinition:
    request = tool.request_type
    if request is None or not _is_model(request):
        raise PackDefinitionError("PK021", f"工具 {tool.id} 的第一个参数要是请求模型（BaseModel）", tool.site,
                                  "请求模型的字段说明就是给模型看的参数说明。")
    if missing(tool.returns):
        raise PackDefinitionError("PK001", f"工具 {tool.id} 没有返回值注解", tool.site)
    try:
        output = contracts.of(tool.returns, tool.site)
    except Exception as exc:
        raise PackDefinitionError("PK021", f"工具 {tool.id} 的返回值转不成 JSON：{exc}", tool.site) from exc
    return ToolDefinition(
        id=tool.id, version=pack.version, description=tool.description,
        implementation=f"capability:{pack.id}:{tool.id}",
        input_contract=contracts.of(request, tool.site), output_contract=output,
        side_effect="pure_read", parallel_safe=tool.parallel_safe, reuse_result=tool.reuse_result,
        model_visible=True, instructions=tool.instructions,
    )


def _step_definition(pack: Pack, step: Step, contracts: ContractBook) -> ToolDefinition:
    if missing(step.returns):
        raise PackDefinitionError("PK001", f"程序步骤 {step.id} 没有返回值注解", step.site)
    input_contract = contracts.bundle(step.id, step.params) if step.params else contracts.loose()
    return ToolDefinition(
        id=step.id, version=pack.version, description=step.description,
        implementation=f"capability:{pack.id}:{step.id}",
        input_contract=input_contract, output_contract=contracts.of(step.returns, step.site),
        side_effect="run_local_write" if _writes_outside(step) else "pure_read",
        parallel_safe=False, reuse_result=False, model_visible=False,
    )


def _model_input(step: ModelStep, spec: ModelSpec, contracts: ContractBook) -> str:
    if spec.single_input:
        return contracts.of(next(iter(step.params.values())), step.site)
    return contracts.bundle(step.id, step.params)


_DRAFT_BUDGET = object()


def _task(pack: Pack, step: ModelStep, spec: ModelSpec, prompt: Prompt, task_id: str, input_contract: str,
          output_contract: str, *, needs_history: bool = False, tool_budget: Any = _DRAFT_BUDGET) -> TaskDefinition:
    """A model step's turn, or (``tool_budget`` the fix request's field) its fix round."""

    return TaskDefinition(
        id=task_id, version=pack.version, description=prompt.description or step.description,
        agent=spec.agent, objective=prompt.objective, input_contract=input_contract, output_contract=output_contract,
        constraints=prompt.constraints, tools=[tool.id for tool in step.tools], recovery=spec.recovery,
        context_fields=list(step.context_fields), static_first=step.static_first,
        shared_fields=list(step.shared_fields), image=step.image,
        needs_history=needs_history or step.needs_history, attention_budget_tokens=step.attention_budget_tokens,
        tool_budget=step.tool_budget if tool_budget is _DRAFT_BUDGET else tool_budget,
        free_rejections=step.free_rejections if step.tools else 0,
    )


def _rule_tools(pack: Pack, step: ModelStep, spec: ModelSpec, contracts: ContractBook) -> list[ToolDefinition]:
    loose = contracts.loose()
    checked = contracts.of(Checked[spec.output], step.site)  # type: ignore[valid-type]

    def internal(suffix: str, output: str, description: str) -> ToolDefinition:
        return ToolDefinition(
            id=f"{step.id}--{suffix}", version=pack.version, description=description,
            implementation=f"capability:{pack.id}:{step.id}--{suffix}", input_contract=loose, output_contract=output,
            side_effect="pure_read", parallel_safe=True, reuse_result=False, model_visible=False,
        )

    found = [
        internal("check", contracts.of(CheckReport, step.site), f"check {step.id} by its rules"),
        internal("settle", checked, f"settle which version of {step.id} is given"),
    ]
    if step.fix_rounds > 1:
        found.append(internal("pick", loose, f"pick the best version of {step.id} so far"))
    if step.apply_fix is not None:
        found.append(internal("apply", contracts.of(spec.output, step.site), f"apply a fix to {step.id}"))
    return found


def _workflow(pack: Pack, trace: WorkflowTrace, actions: list[dict[str, Any]], contracts: ContractBook) -> WorkflowDefinition:
    input_contract = contracts.of(trace.input_type, None) if trace.input_type is not None else None
    output_contract = None
    if trace.output_type is not None and trace.output_type is not type(None):
        output_contract = contracts.of(trace.output_type, trace.flow.site if trace.flow else None)
    return WorkflowDefinition(
        id=trace.id, version=pack.version, description=trace.description or trace.id,
        tasks=list(trace.tasks), recovery=list(trace.recovery), interactions=list(trace.interactions),
        outputs=list(trace.outputs), input_variable=trace.input_variable, input_contract=input_contract,
        output_contract=output_contract, max_iterations=trace.max_iterations, state=dict(trace.state),
        actions=actions,
    )


def _agent(pack: Pack, tracer: Tracer, base: DefinitionRegistry, agent_id: str, use: dict[str, list[str]]) -> AgentDefinition:
    declared = tracer.agents.get(agent_id)
    legacy = base.get(DefinitionKind.AGENT, agent_id)
    merged = {name: list(use.get(name, [])) for name in ("tools", "accepts", "produces")}
    if isinstance(legacy, AgentDefinition):
        for name in merged:
            for value in getattr(legacy, name):
                if value not in merged[name]:
                    merged[name].append(value)
    if declared is None:
        assert isinstance(legacy, AgentDefinition)
        return legacy.model_copy(update=merged)
    description, instructions = _read_agent(pack, declared)
    return AgentDefinition(
        id=declared.id, version=pack.version, description=description or declared.id, instructions=instructions,
        model=declared.model, profile=declared.profile, conversation_mode=declared.conversation_mode,
        limits=dict(declared.limits), **merged,
    )


def _kernel_error(exc: Exception, sourcemap: SourceMap) -> PackDefinitionError:
    text = str(exc)
    site = sourcemap.locate(text)
    hint = ""
    if "not defined on every" in text or "undefined variable" in text:
        hint = "这个值只在 when 的一个分支里产生；在另一个分支里也给它一个值，或者把调用移到 when 外面。"
    elif "back edge" in text:
        hint = "repeat 要有出口：循环体里用 when，一支 again、一支不 again；或者给 @flow 写 max_iterations。"
    return PackDefinitionError("PK030", f"内核编译没通过：{text}", site, hint)


def _warnings(pack: Pack, tracer: Tracer, actions: dict[str, list[dict[str, Any]]]) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    defined: list[Any] = []
    for module in _pack_modules(pack):
        for value in list(vars(module).values()):
            if isinstance(value, (Step, Tool, ModelStep, Flow, Rule)) and all(value is not item for item in defined):
                defined.append(value)
    for value in defined:
        if id(value) in tracer.used_objects:
            continue
        if isinstance(value, Rule):
            found.append(Diagnostic("PK006", f"规则 {value.id} 定义了没用", value.site))
        else:
            found.append(Diagnostic("PK022", f"{value.kind} {value.id} 定义了没用到", value.site))
    reads: dict[str, set[str]] = {}
    for workflow_id, items in actions.items():
        reads[workflow_id] = set().union(*(read_variables(action) for action in items)) if items else set()
    for step_id, uses in tracer.step_results.items():
        step = next(item for item in tracer.by_kind(Step) if item.id == step_id)
        if _writes_outside(step) or step.publishes:
            continue
        for trace, var in uses:
            if var not in reads.get(trace.id, set()):
                found.append(Diagnostic("PK022", f"调用了 {step_id} 却没用它的结果（它也不写交付物、不发布条目）",
                                        step.site))
    domain = pack.root / "domain"
    if domain.is_dir():
        for path in sorted(domain.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), start=1):
                if re.search(r"^\s*(from|import)\s+[\w.]*packkit", line):
                    found.append(Diagnostic("PK027", "domain/ 里导入了 packkit", Site(str(path), number),
                                            "领域函数不依赖 packkit，才能单测和复用。"))
    legacy_steps = sorted(step.id for step in tracer.by_kind(Step) if step.legacy_files and not step.files)
    if legacy_steps:
        found.append(Diagnostic("PK028", f"还直接读写运行目录、没写明读哪些文件的步骤（legacy_files，没有 files；"
                                         f"它们只在前面的步骤都重放时才重放）：{'、'.join(legacy_steps)}",
                                Site(str(pack.root / "pack.py"), 1)))
    return found


def check_determinism(pack: Pack) -> Diagnostic | None:
    """PK029: two builds of the same source give the same definitions."""

    first = build(pack)
    second = build(pack)
    if first.definitions_json() != second.definitions_json():
        return Diagnostic("PK029", "同一份源码两次编译的结果不同（追踪不确定）", Site(str(pack.root / "pack.py"), 1),
                          "流程里不要依赖集合顺序、时间或随机数。")
    return None


def definitions_of(compiled: CompiledPack, kinds: Iterable[DefinitionKind] | None = None) -> list[Any]:
    wanted = set(kinds) if kinds is not None else None
    return [item for item in compiled.registry.all() if wanted is None or item.kind in wanted]


_ = (BaseModel, ContractDefinition, CallRecord, Callable, site_of)

__all__ = ["CompiledPack", "Tracer", "build", "check_determinism", "definitions_of"]
