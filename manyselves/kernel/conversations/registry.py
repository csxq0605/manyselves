"""Pure identity rules shared by conversation registries."""

from .models import ConversationKey, ConversationMode, ConversationRecord


def storage_key_for(key: ConversationKey, run_id: str) -> str:
    scope = "persistent" if key.mode is ConversationMode.PERSISTENT else run_id
    return f"{key.mode}:{scope}:{key.agent_id}:{key.value}"


def make_record(key: ConversationKey, run_id: str, conversation_id: str) -> ConversationRecord:
    return ConversationRecord(
        conversation_id=conversation_id,
        key=key,
        run_id=None if key.mode is ConversationMode.PERSISTENT else run_id,
    )
