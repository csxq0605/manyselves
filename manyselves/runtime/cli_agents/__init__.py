"""Off-the-shelf coding-agent CLIs as durable, metered runtime steps.

See ``step.cli_step`` for the entry point used inside a durable flow.
"""
from manyselves.runtime.cli_agents.adapters import (
    ClaudeCodeAdapter,
    CliAdapter,
    CliUsage,
    CodexExecAdapter,
    CommandAdapter,
)
from manyselves.runtime.cli_agents.authority import AuthorityPlan, Constraint, Part, plan_authority
from manyselves.runtime.cli_agents.budget import BudgetExhaustedError, BudgetLedger, Grant, summary
from manyselves.runtime.cli_agents.checks import Check, CheckResult, feedback, run_check
from manyselves.runtime.cli_agents.gateway import GatewayTool
from manyselves.runtime.cli_agents.organization import (
    Contribution,
    Organization,
    Revision,
    allocate,
    measure_contributions,
    revise_plan,
    score_of,
)
from manyselves.runtime.cli_agents.step import (
    CliStepFailedError,
    CliStepResult,
    check_step,
    cli_step,
    run_cli_attempt,
)

__all__ = [
    "AuthorityPlan", "BudgetExhaustedError", "BudgetLedger", "Check", "CheckResult", "ClaudeCodeAdapter", "CliAdapter",
    "CliStepFailedError", "CliStepResult", "CliUsage", "CodexExecAdapter", "CommandAdapter", "Constraint", "Contribution",
    "GatewayTool", "Grant", "Organization", "Part", "Revision", "allocate", "check_step", "cli_step", "feedback",
    "measure_contributions", "plan_authority", "revise_plan", "run_check", "run_cli_attempt", "score_of", "summary",
]
