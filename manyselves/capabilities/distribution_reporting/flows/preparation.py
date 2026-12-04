"""full-report's preparation: the flow, as the YAML wrote it (migration phase M).

The program builds the manifest of the frozen inputs, reads the section
tree from the S4-6 workbook, parses and normalizes the evidence, checks
its coverage, loads the optional chapter 4 plan and persists the
preparation, all in the Run; no model is asked.  full-report (YAML) and
evidence readiness (a supplement) call it by its workflow id, its context
under the YAML's variable (``preparation-context``).

The YAML's branch that restored a saved preparation read a variable
nothing set, so it never ran; it is not written here.
"""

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
