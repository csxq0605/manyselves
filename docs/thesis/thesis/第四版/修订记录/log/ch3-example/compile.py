import sys
from pathlib import Path
from manyselves.kernel.definitions import load_capability
from manyselves.kernel.definitions.models import DefinitionKind
from manyselves.kernel.executors import build_builtin_executor_registry
from manyselves.kernel.workflow import WorkflowCompiler, CompilerError
cap, reg = load_capability(Path(sys.argv[1])/"capability.yaml")
wf = reg.require(DefinitionKind.WORKFLOW, "multi-object-check")
try:
    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(wf, reg)
    print("OK: compiled;", len(plan.actions), "actions; subplans", sorted(plan.subworkflow_plans))
except CompilerError as e:
    print("REJECTED:", e)
