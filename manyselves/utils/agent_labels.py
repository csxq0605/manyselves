"""Shared agent display labels for UI and queue summaries."""

from __future__ import annotations

from ..interfaces.types import AgentId, AgentType, normalize_agent_id

AGENT_LABELS: dict[str, dict[str, str]] = {
    "main": {"name": "Main"},
    # Compatibility labels for historical task/message records; these are not
    # offered by the current Main-only GUI selector.
    "data_analysis": {"name": "Data Analysis"},
    "plotting": {"name": "Plotting"},
    "theory": {"name": "Theory"},
    "report": {"name": "Report"},
    "sub": {"name": "Select"},
}


def normalize_agent_type(agent_type: AgentId | AgentType) -> str:
    return normalize_agent_id(agent_type or "").strip()


def get_agent_name(agent_type: AgentId | AgentType) -> str:
    agent_key = normalize_agent_type(agent_type)
    role_key, separator, session_id = agent_key.partition("--session-")
    if role_key in AGENT_LABELS:
        name = AGENT_LABELS[role_key]["name"]
    else:
        name = role_key.replace("_", " ").replace("-", " ").title() or "Agent"
    if separator:
        return f"{name} · {session_id[-4:]}"
    return name


def get_agent_badge(agent_type: AgentId | AgentType) -> str:
    """Get text badge for an agent type (no icon, just name)."""
    return get_agent_name(agent_type)


def get_agent_title(agent_type: AgentId | AgentType) -> str:
    """Get full title for an agent type."""
    name = get_agent_name(agent_type)
    role, separator, instance = name.partition(" · ")
    if separator:
        return f"{role} Agent · {instance}"
    return f"{name} Agent"
