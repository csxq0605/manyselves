from manyselves.runtime.durable import AgentSpec, OutputSpec

from .types import RecordSummary, Summary

# Each agent's standing instructions are its md file; every conversation of theirs lasts the run.
DIAGNOSTICIAN = AgentSpec("energy-diagnostician", instructions="agents/energy-diagnostician.md", conversation_mode="run")
MANIFEST_DRAFTER = AgentSpec("manifest-drafter", instructions="agents/manifest-drafter.md", conversation_mode="run")
CALIBER_DRAFTER = AgentSpec("caliber-drafter", instructions="agents/caliber-drafter.md", conversation_mode="run")
AGENTS = [DIAGNOSTICIAN, MANIFEST_DRAFTER, CALIBER_DRAFTER]

# The output's id is the one runs published before the card track was gone (2026-12-06).
CANDIDATE_RECORD = OutputSpec(
    id="candidate-register", label="数据和差额（运行记录）", type=RecordSummary, description="What the program read and computed from one site's meter data and what the drafters inferred, for a person to check before a diagnosis"
)

DIAGNOSIS = OutputSpec(id="energy-diagnosis", label="能效诊断待选稿和选择表（按业务问题）", type=Summary, description="The whole diagnosis by business question, a draft for a person to review")

DIAGNOSIS_REPORT = OutputSpec(id="energy-diagnosis-report", label="能效诊断报告（人选定）", type=Summary, description="The formal diagnosis report assembled from what a person chose")
