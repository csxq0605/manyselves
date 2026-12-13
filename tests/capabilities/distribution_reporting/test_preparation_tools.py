"""Typed, deterministic preparation steps."""
from importlib import import_module
from types import SimpleNamespace

from manyselves.capabilities.distribution_reporting.workflows import (
    Preparation,
    reporting_preparation,
)

PREPARATION_CONTEXT_MODULE = (
    "manyselves.capabilities.distribution_reporting.runtime.models.preparation"
)
def test_preparation_context_is_capability_owned_and_typed() -> None:
    preparation = import_module(PREPARATION_CONTEXT_MODULE)

    context_type = getattr(preparation, "PreparationContext")
    assert context_type.__module__ == PREPARATION_CONTEXT_MODULE

    # The context is a persisted carrier, not an untyped Reporting state dict.
    context = context_type.model_construct()
    assert isinstance(context, context_type)
    assert hasattr(context_type, "model_fields")



async def test_preparation_steps_are_ordered_and_typed(tmp_path):
    calls = []
    async def step(name, operation, context, *, output_model):
        assert callable(operation)
        assert output_model is Preparation
        calls.append(name)
        return context

    ctx = SimpleNamespace(workspace=tmp_path, knowledge_root=None, step=step)
    value = Preparation(run_id="prep", request={"instruction": "Prepare"})
    assert await reporting_preparation(value, ctx) is value
    assert calls == [
        "build_manifest", "prepare_report_taxonomy", "parse_artifacts",
        "normalize_evidence", "evaluate_coverage", "load_special_topic_plan",
        "persist", "finalize_preparation",
    ]
