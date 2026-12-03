"""Who works on the diagnosis, and what it delivers."""

from manyselves.packkit import Output

from .types import Summary

# The diagnostician's agent stays the YAML one (agents/energy-diagnostician.md) in migration phase M.
DIAGNOSTICIAN = "energy-diagnostician"

DIAGNOSIS = Output(id="energy-diagnosis", label="能效诊断待选稿和选择表（按业务问题）", type=Summary,
                   description="The whole diagnosis by business question, a draft for a person to review")
