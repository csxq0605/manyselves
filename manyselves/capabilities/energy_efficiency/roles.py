"""Who does the work, and what each entrypoint delivers."""

from manyselves.packkit import Output

from .types import RegisterSummary, ReportSummary, Summary

# The agents stay the YAML ones (agents/*.md) in migration phase M.
DIAGNOSTICIAN = "energy-diagnostician"
MANIFEST_DRAFTER = "manifest-drafter"
CALIBER_DRAFTER = "caliber-drafter"
LOSS_ANALYST = "loss-analyst"

CANDIDATE_REGISTER = Output(id="candidate-register", label="候选损耗项清单", type=RegisterSummary,
                            description="Candidate loss items with how each was found and the program's replay, "
                                        "for a person to mark")

DIAGNOSIS = Output(id="energy-diagnosis", label="能效诊断待选稿和选择表（按业务问题）", type=Summary,
                   description="The whole diagnosis by business question, a draft for a person to review")

DIAGNOSIS_REPORT = Output(id="energy-diagnosis-report", label="能效诊断报告（人选定）", type=Summary,
                          description="The formal diagnosis report assembled from what a person chose")

REPORT = Output(id="energy-report", label="能效诊断报告", type=ReportSummary,
                description="Report of the loss items a person or a person-written rule kept")
