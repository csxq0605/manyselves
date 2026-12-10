from __future__ import annotations

from typing import TYPE_CHECKING

from ..runtime.services import RuntimeServicesView

if TYPE_CHECKING:
    from ..runtime.providers.base import LLMProvider
    from .runtime_host import RuntimeHost


def build_runtime_services_view(host: RuntimeHost) -> RuntimeServicesView:

    return RuntimeServicesView(
        workspace=host.workspace,
        bus=host.bus,
        active_provider=None,
        agent_defaults=host.config_manager.config.agents.defaults,
        global_knowledge_root=getattr(host, "global_knowledge_root", None),
        resolve_provider=lambda: _active_provider(host),
        resolve_defaults=lambda: host.config_manager.config.agents.defaults,
    )


def _active_provider(host: RuntimeHost) -> LLMProvider | None:
    manager = host.loop_manager
    main_loop = manager.get_loop("main") if manager is not None else None

    provider = getattr(main_loop, "llm_provider", None)
    if provider is None:
        provider_manager = getattr(manager, "_provider_manager", None) if manager is not None else None
        if provider_manager is not None:
            try:
                provider = provider_manager.get_active_provider()
            except ValueError:
                # ProviderManager's existing no-active-provider/degraded mode.
                provider = None

    return provider


__all__ = ["build_runtime_services_view"]
