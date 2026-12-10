from __future__ import annotations

from manyselves.packkit import flow

from ..steps.preparation import (
    build_manifest,
    evaluate_coverage,
    finalize_preparation,
    load_special_topic_plan,
    normalize_evidence,
    parse_artifacts,
    persist_preparation_snapshot,
    prepare_report_taxonomy,
)
from ..types import Preparation


@flow(id="distribution-reporting-preparation", input_variable="preparation-context")
def reporting_preparation(context: Preparation) -> Preparation:
    """Deterministic Reporting preparation of the Run's frozen inputs."""
    context = build_manifest(context)
    context = prepare_report_taxonomy(context)
    context = parse_artifacts(context)
    context = normalize_evidence(context)
    context = evaluate_coverage(context)
    context = load_special_topic_plan(context)
    context = persist_preparation_snapshot(context)
    return finalize_preparation(context)
