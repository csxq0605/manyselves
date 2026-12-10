from __future__ import annotations

#: Default model id per provider type. ``custom`` has no default.
DEFAULT_MODELS: dict[str, str] = {
    "anthropic": "claude-sonnet-4-20250514",
    "openai": "mimo-v2.5-pro",
    "google": "gemini-2.0-flash-exp",
    "deepseek": "deepseek-chat",
    "openrouter": "anthropic/claude-sonnet-4.6",
    "groq": "llama-3.3-70b-versatile",
    "custom": "",
}

#: Default OpenAI-compatible API base URL per provider type. Providers not
#: listed here rely on the SDK's own default (e.g. the official OpenAI endpoint).
DEFAULT_API_BASES: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
}
