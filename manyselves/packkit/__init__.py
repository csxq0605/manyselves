"""Writing a Capability as a pack: Python for the structure, Markdown for the prompts.

``packkit.testing`` holds the gates a migration step is checked with:
the plan skeleton (G1), behaviour recordings of scripted runs (G2) and the
model guard used when a run is executed again without calling a model (G3).
"""

from .context import RuleContext, StepContext, ToolContext
from .flow import (
    Cond,
    Each,
    Flow,
    Fresh,
    Joined,
    LegacyFlow,
    Ref,
    again,
    ask,
    cases,
    conversation,
    each,
    field,
    flow,
    fork,
    in_order,
    publish,
    repeat,
    resume_conversation,
    stop,
    together,
    value,
    when,
)
from .model import LegacyTask, ModelStep, model_step
from .pack import Agent, Choice, Interaction, LegacyYaml, Output, Pack, RerunContext, StartContext
from .rules import Rule, rule
from .step import Step, step
from .tool import Tool, tool
from .types import (
    BusinessError,
    Checked,
    Conversation,
    JournalEntry,
    Keyed,
    LegacySchema,
    Problem,
    RejectedCall,
    Stored,
)

__all__ = [
    "Agent", "BusinessError", "Checked", "Choice", "Cond", "Conversation", "Each", "Flow", "Fresh", "Interaction",
    "Joined", "JournalEntry", "Keyed", "LegacyFlow", "LegacySchema", "LegacyTask", "LegacyYaml", "ModelStep", "Output", "Pack",
    "Problem", "Ref", "RejectedCall", "RerunContext", "Rule", "RuleContext", "StartContext", "Step", "StepContext", "Stored", "Tool",
    "ToolContext", "again", "ask", "cases", "conversation", "each", "field", "flow", "fork", "in_order", "model_step",
    "publish", "repeat", "resume_conversation", "rule", "step", "stop", "together", "tool", "value", "when",
]
