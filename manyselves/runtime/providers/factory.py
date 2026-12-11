from loguru import logger

from .anthropic_provider import AnthropicProvider
from .base import LLMProvider
from .defaults import DEFAULT_API_BASES, DEFAULT_MODELS
from .openai_provider import OpenAICompatProvider

# All supported provider types
ALL_PROVIDER_TYPES = ("anthropic", "openai", "google", "deepseek", "openrouter", "groq", "custom")


class ProviderFactory:
    @staticmethod
    def create_provider(
        provider_type: str,
        api_key: str,
        api_base: str | None = None,
        model: str | None = None,
        extra_headers: dict[str, str] | None = None,
        *,
        context_window: int | None = None,
        max_output_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> LLMProvider:
        if provider_type not in ALL_PROVIDER_TYPES:
            raise ValueError(f"Unknown provider type: {provider_type}")

        default_model = model or DEFAULT_MODELS.get(provider_type, "")
        # Fall back to the canonical base for this provider type so runtime
        # resolves the same endpoint the GUI pre-fills, even if the config
        # omits an explicit base.
        resolved_base = api_base or DEFAULT_API_BASES.get(provider_type)

        if provider_type == "anthropic":
            provider: LLMProvider = AnthropicProvider(api_key, resolved_base, default_model, extra_headers)
        else:
            provider = OpenAICompatProvider(api_key=api_key, api_base=resolved_base, model=default_model, provider_type=provider_type, extra_headers=extra_headers, reasoning_effort=reasoning_effort)
        provider.context_window = context_window
        provider.max_output_tokens = max_output_tokens
        return provider


class ProviderManager:
    def __init__(self):
        self._providers: dict[str, LLMProvider] = {}
        self._active_key: str | None = None

    def register_provider(self, key: str, provider: LLMProvider) -> None:
        self._providers[key] = provider
        logger.debug("Registered provider: {}", key)

        if self._active_key is None:
            self._active_key = key

    def get_active_provider(self) -> LLMProvider:
        if self._active_key is None:
            raise ValueError("No active provider")
        return self._providers[self._active_key]

    def set_active_provider(self, key: str) -> None:
        if key not in self._providers:
            raise ValueError(f"Provider not registered: {key}")
        self._active_key = key
        logger.info("Active provider set to: {}", key)

    def get_available_providers(self) -> list[str]:
        return list(self._providers.keys())

    def has_provider(self, key: str) -> bool:
        return key in self._providers
