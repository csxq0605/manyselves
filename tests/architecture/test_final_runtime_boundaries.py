"""Characterize the final definition-driven runtime ownership boundaries.

These tests intentionally describe the target architecture rather than the
temporary compatibility layout.  Each assertion isolates one migration seam
so production code can move toward the final shape one boundary at a time.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPOSITORY_ROOT / "manyselves"
REPORTING_CAPABILITY_ROOT = PACKAGE_ROOT / "capabilities" / "distribution_reporting"

GENERIC_LAYER_ROOTS = (
    PACKAGE_ROOT / "runtime",
    PACKAGE_ROOT / "application",
    PACKAGE_ROOT / "webapi",
)
REPORTING_DOMAIN_PREFIX = "manyselves.core.reporting"

REPORTING_ENTRYPOINTS = {
    "full-report",
    "render-existing",
    "extract-template-skills",
    "triage-writing-lessons",
}


def _source_module(source_path: Path) -> tuple[str, list[str]]:
    relative = source_path.relative_to(REPOSITORY_ROOT).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__init__":
        module_parts = parts[:-1]
        package_parts = module_parts
    else:
        module_parts = parts
        package_parts = parts[:-1]
    return ".".join(module_parts), package_parts


def _read_python_source(source_path: Path) -> str:
    return source_path.read_text(encoding="utf-8-sig")


def _resolved_imports(source_path: Path) -> list[str]:
    """Return absolute import targets, including targets written relatively."""

    tree = ast.parse(_read_python_source(source_path), filename=str(source_path))
    _module, package_parts = _source_module(source_path)
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            ascend = node.level - 1
            base = package_parts[: len(package_parts) - ascend]
            suffix = node.module.split(".") if node.module else []
            imports.append(".".join([*base, *suffix]))
        elif node.module:
            imports.append(node.module)
    return imports


def _python_sources(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)


def _reporting_domain_import_violations(root: Path) -> dict[str, list[str]]:
    violations: dict[str, list[str]] = {}
    for source_path in _python_sources(root):
        forbidden = sorted(
            {
                module
                for module in _resolved_imports(source_path)
                if module == REPORTING_DOMAIN_PREFIX
                or module.startswith(f"{REPORTING_DOMAIN_PREFIX}.")
            }
        )
        if forbidden:
            violations[source_path.relative_to(REPOSITORY_ROOT).as_posix()] = forbidden
    return violations


def test_generic_runtime_application_and_webapi_do_not_import_reporting_domain() -> None:
    """Generic infrastructure must not acquire a Distribution Reporting identity."""

    violations = {
        relative_path: imports
        for root in GENERIC_LAYER_ROOTS
        for relative_path, imports in _reporting_domain_import_violations(root).items()
    }

    assert violations == {}


def test_distribution_runtime_binding_does_not_depend_on_legacy_reporting_host() -> None:
    """The Capability's binding is its pack's own (``pack.py``), not the old facade."""

    source_path = REPORTING_CAPABILITY_ROOT / "pack.py"
    imports = _resolved_imports(source_path)
    forbidden_imports = sorted(
        module
        for module in imports
        if module == "manyselves.application.reporting_facade"
        or module.startswith("manyselves.application.reporting_facade.")
        or module == REPORTING_DOMAIN_PREFIX
        or module.startswith(f"{REPORTING_DOMAIN_PREFIX}.")
    )

    assert forbidden_imports == []


def test_workflow_projection_uses_neutral_runtime_services_name() -> None:
    """The generic Application projection must not name one Capability host."""

    source_path = PACKAGE_ROOT / "application" / "workflow_projection.py"
    tree = ast.parse(_read_python_source(source_path), filename=str(source_path))
    constructor = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    arguments = {
        argument.arg
        for argument in [*constructor.args.args, *constructor.args.kwonlyargs]
    }

    assert "runtime_services" in arguments
    assert "reporting_adapter" not in arguments


def test_distribution_capability_does_not_import_core_reporting() -> None:
    """Capability runtime and adapters must not re-enter the retired Core domain."""

    assert _reporting_domain_import_violations(REPORTING_CAPABILITY_ROOT) == {}


def test_capability_runtime_does_not_import_application_layer() -> None:
    """Capability composition depends on Runtime ports, never Application DTOs."""

    violations: dict[str, list[str]] = {}
    for source_path in _python_sources(PACKAGE_ROOT / "capabilities"):
        forbidden = sorted(
            {
                module
                for module in _resolved_imports(source_path)
                if module == "manyselves.application"
                or module.startswith("manyselves.application.")
            }
        )
        if forbidden:
            violations[source_path.relative_to(REPOSITORY_ROOT).as_posix()] = forbidden

    assert violations == {}


def test_unused_gate_definition_surface_is_absent() -> None:
    """Business acceptance stays in contracts/control flow, not an empty Gate API."""

    gate_definitions = [
        path
        for root in (PACKAGE_ROOT / "capabilities").iterdir()
        for path in (root / "gates").glob("*")
        if path.is_file() and path.name != ".gitkeep"
    ]
    definition_source = _read_python_source(
        PACKAGE_ROOT / "kernel" / "definitions" / "models.py"
    )
    workflow_source = _read_python_source(
        PACKAGE_ROOT / "kernel" / "durable.py"
    )

    assert gate_definitions == []
    assert "GateDefinition" not in definition_source
    assert "EVALUATE_GATE" not in workflow_source


def test_agent_loop_has_no_unused_pre_send_gate_algorithm() -> None:
    """A dead hash-based Provider guard is not part of Workflow control flow."""

    loop_source = _read_python_source(
        PACKAGE_ROOT / "runtime" / "loops" / "agent_loop.py"
    )

    assert "ContextGateDecision" not in loop_source
    assert "pre_send_context_gate" not in loop_source
    assert "pre_send_context_guard" not in loop_source
    assert "_context_payload_fingerprint" not in loop_source


def test_generic_agent_execution_uses_capability_neutral_vocabulary() -> None:
    """Runtime execution names one typed workflow, not Distribution Reporting."""

    source_paths = [
        *_python_sources(PACKAGE_ROOT / "runtime" / "loops"),
        PACKAGE_ROOT / "runtime" / "usage_ledger.py",
        PACKAGE_ROOT / "application" / "runtime_host.py",
    ]
    violations = {
        path.relative_to(REPOSITORY_ROOT).as_posix(): ["reporting"]
        for path in source_paths
        if "reporting" in _read_python_source(path).casefold()
    }

    assert violations == {}


def test_generic_host_is_the_only_packaged_workflow_executor() -> None:
    """Historical test executors must not remain in the production package."""

    assert not _python_sources(PACKAGE_ROOT / "kernel" / "executors")
    assert not _python_sources(PACKAGE_ROOT / "kernel" / "workflow")
    assert not (PACKAGE_ROOT / "runtime" / "workflow_host.py").exists()
    assert (PACKAGE_ROOT / "runtime" / "durable_binding.py").is_file()


def test_kernel_has_only_pure_dependencies_and_no_io_calls():
    allowed = {
        "__future__", "collections", "copy", "dataclasses", "enum", "json", "jsonschema",
        "pydantic", "re", "referencing", "typing",
    }
    io_calls = {
        "open", "input", "print", "read_text", "read_bytes", "write_text", "write_bytes",
        "mkdir", "unlink", "iterdir", "glob", "rglob", "stat", "exists", "is_file",
        "is_dir", "connect", "sendall", "recv", "__import__", "import_module",
    }
    violations = []
    for path in _python_sources(PACKAGE_ROOT / "kernel"):
        for target in _resolved_imports(path):
            if target == "manyselves.kernel" or target.startswith("manyselves.kernel."):
                continue
            if target.split(".")[0] not in allowed and target != "pathlib":
                violations.append((path.name, target))
        tree = ast.parse(_read_python_source(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "pathlib":
                if any(name.name != "PurePath" for name in node.names):
                    violations.append((path.name, node.lineno))
            if isinstance(node, ast.Import) and any(name.name == "pathlib" for name in node.names):
                violations.append((path.name, node.lineno))
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func).rsplit(".", 1)[-1]
                if name in io_calls:
                    violations.append((path.name, node.lineno, name))
    assert violations == []


def test_runtime_and_capabilities_do_not_import_legacy_core_substrate() -> None:
    """Execution infrastructure is Runtime-owned; Core keeps product services."""

    violations: dict[str, list[str]] = {}
    for root in (PACKAGE_ROOT / "runtime", PACKAGE_ROOT / "capabilities"):
        for source_path in _python_sources(root):
            forbidden = sorted(
                {
                    module
                    for module in _resolved_imports(source_path)
                    if module == "manyselves.core"
                    or module.startswith("manyselves.core.")
                }
            )
            if forbidden:
                violations[source_path.relative_to(REPOSITORY_ROOT).as_posix()] = forbidden

    assert violations == {}


def test_generic_python_sources_do_not_embed_reporting_role_ids() -> None:
    """Friendly domain labels belong to the Capability, not generic utilities."""

    forbidden = (
        "module-auditor-",
        "cross-owner-",
        "chief-editor",
        "chief-chapter-",
        "final-chapter-",
        "template-distiller",
        "evidence-auditor",
    )
    violations = {
        source_path.relative_to(REPOSITORY_ROOT).as_posix(): sorted(
            token for token in forbidden if token in _read_python_source(source_path)
        )
        for source_path in _python_sources(PACKAGE_ROOT)
        if REPORTING_CAPABILITY_ROOT not in source_path.parents
        and any(token in _read_python_source(source_path) for token in forbidden)
    }

    assert violations == {}


def test_webapi_does_not_mount_or_construct_legacy_reporting_facade() -> None:
    """Generic Workflow HTTP is the only production reporting run boundary."""

    main_source = _read_python_source(PACKAGE_ROOT / "webapi" / "main.py")
    lifespan_source = _read_python_source(PACKAGE_ROOT / "webapi" / "lifespan.py")
    tenant_source = _read_python_source(
        PACKAGE_ROOT / "webapi" / "tenant_runtime.py"
    )

    assert "reporting_router" not in main_source
    assert "ReportingFacade" not in lifespan_source
    assert "ReportingFacade" not in tenant_source
    assert not (PACKAGE_ROOT / "application" / "reporting_facade.py").exists()
    assert not (PACKAGE_ROOT / "webapi" / "routes" / "reporting.py").exists()
    assert not (PACKAGE_ROOT / "webapi" / "schemas" / "reporting.py").exists()


def test_packaging_does_not_publish_the_legacy_reporting_headless_service() -> None:
    """FastAPI plus generic Capability bindings replace the old report-only API."""

    project_config = (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "manyselves-headless" not in project_config
    assert not (PACKAGE_ROOT / "headless_service.py").exists()
    for filename in (
        "headless_runtime.py",
        "web_runtime.py",
        "production_runtime.py",
        "job_runtime.py",
    ):
        assert not (PACKAGE_ROOT / "core" / "reporting" / filename).exists()


def test_no_compatibility_module_or_script_reenters_core_reporting() -> None:
    """Retired Core Reporting must not remain reachable through helper shims."""

    assert not (PACKAGE_ROOT / "core" / "context_manifest.py").exists()
    assert not (PACKAGE_ROOT / "core" / "tools" / "skill_evolution_tools.py").exists()
    assert not (REPOSITORY_ROOT / "scripts" / "benchmark_reporting_orchestration.py").exists()
    assert not (REPOSITORY_ROOT / "scripts" / "preview_reporting_storage.py").exists()


def test_main_reporting_entrypoint_is_capability_owned_not_runtime_owned() -> None:
    """The Demo command may reach file workflows without living in generic Runtime."""

    manager_source = _read_python_source(
        PACKAGE_ROOT / "runtime" / "loops" / "manager.py"
    )
    loop_source = _read_python_source(
        PACKAGE_ROOT / "runtime" / "loops" / "agent_loop.py"
    )
    prompt_source = (PACKAGE_ROOT / "templates" / "agents" / "main_agent.md").read_text(
        encoding="utf-8"
    )
    capability_adapter_source = _read_python_source(
        REPORTING_CAPABILITY_ROOT / "adapters" / "main_tool.py"
    )

    for legacy_tool in (
        "resume_reporting_workflow",
        "revise_reporting_workflow",
        "cancel_reporting_workflow",
        "get_reporting_workflow_status",
        "project_skill_evolution",
        "run_product_skill_maintainer",
    ):
        assert legacy_tool not in manager_source
        assert legacy_tool not in loop_source
        assert legacy_tool not in prompt_source
    assert "run_reporting_workflow" not in manager_source
    assert "run_reporting_workflow" not in loop_source
    assert "RunReportingWorkflowTool" not in manager_source
    assert "RunReportingWorkflowTool" not in loop_source
    assert 'name = "run_reporting_workflow"' in capability_adapter_source
    # The kernel's Main prompt stays generic; the report part lives in the
    # Capability and is appended by the prompt loader.
    assert "run_reporting_workflow" not in prompt_source
    assert "配电" not in prompt_source
    capability_prompt = (REPORTING_CAPABILITY_ROOT / "main_agent.md").read_text(
        encoding="utf-8"
    )
    assert "run_reporting_workflow" in capability_prompt
    assert "ProjectSkillEvolutionTool" not in manager_source
    assert "RunProductSkillMaintainerTool" not in manager_source
    assert "load_packaged_agents" not in manager_source
    assert "PromptAssembler" not in manager_source
    assert not (PACKAGE_ROOT / "core" / "tools" / "reporting_tool.py").exists()


def test_desktop_agent_ui_does_not_special_case_reporting_workflows() -> None:
    """The desktop GUI has been removed; no PyQt6 imports must remain in manyselves/."""

    assert not (PACKAGE_ROOT / "gui").exists()
    pyqt_imports = [
        str(source_path.relative_to(PACKAGE_ROOT))
        for source_path in _python_sources(PACKAGE_ROOT)
        if "PyQt6" in _read_python_source(source_path) or "pyqt6" in _read_python_source(source_path)
    ]
    assert pyqt_imports == []


def test_distribution_contract_models_are_owned_by_the_capability() -> None:
    """The pack's contracts must resolve into the Capability package, never core.reporting."""

    from manyselves.capabilities.distribution_reporting.pack import PACK
    from manyselves.kernel.definitions import ContractDefinition, DefinitionKind

    _capability, registry = PACK.load()
    violations: dict[str, str] = {}
    for contract in registry.all(DefinitionKind.CONTRACT):
        model = contract.model if isinstance(contract, ContractDefinition) else None
        if isinstance(model, str) and (
            model == REPORTING_DOMAIN_PREFIX
            or model.startswith(f"{REPORTING_DOMAIN_PREFIX}.")
        ):
            violations[contract.id] = model

    assert violations == {}


def test_declarative_reporting_runner_does_not_inherit_legacy_runner() -> None:
    """Declarative execution must compose Capability services directly."""

    violations: dict[str, list[str]] = {}
    for source_path in _python_sources(PACKAGE_ROOT):
        tree = ast.parse(_read_python_source(source_path), filename=str(source_path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if node.name != "DeclarativeReportWorkflowRunner":
                continue
            bases = [ast.unparse(base) for base in node.bases]
            if any(base.rsplit(".", maxsplit=1)[-1] == "ReportWorkflowRunner" for base in bases):
                violations[source_path.relative_to(REPOSITORY_ROOT).as_posix()] = bases

    assert violations == {}


def test_legacy_core_reporting_python_package_is_absent() -> None:
    """Distribution Reporting implementation must be physically Capability-owned."""

    assert _python_sources(PACKAGE_ROOT / "core" / "reporting") == []


def test_all_reporting_operations_are_declared_workflow_entrypoints() -> None:
    """The public report operations must start durable workflows."""

    from manyselves.capabilities.distribution_reporting.pack import PACK
    from manyselves.kernel.definitions import DefinitionKind

    capability, registry = PACK.load()
    declared_entrypoints = set(capability.entrypoints)
    workflow_ids = {definition.id for definition in registry.all(DefinitionKind.WORKFLOW)}

    assert REPORTING_ENTRYPOINTS == declared_entrypoints
    assert declared_entrypoints <= workflow_ids
