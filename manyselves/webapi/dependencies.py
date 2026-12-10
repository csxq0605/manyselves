import inspect
from collections.abc import Awaitable, Callable
from typing import Any, cast

from fastapi import Request

from ..application.global_knowledge_service import GlobalKnowledgeService
from ..application.runtime_facade import RuntimeFacade
from ..application.runtime_host import RuntimeHost
from .tenant_runtime import request_runtime_state

RuntimeHostProvider = Callable[[], RuntimeHost | Awaitable[RuntimeHost]]


def get_runtime_host(request: Request) -> RuntimeHost | None:
    return cast(RuntimeHost | None, getattr(request_runtime_state(request), "runtime_host", None))


def get_runtime_facade(request: Request) -> RuntimeFacade | None:
    return cast(RuntimeFacade | None, getattr(request_runtime_state(request), "runtime_facade", None))


def get_global_knowledge_service(request: Request) -> GlobalKnowledgeService | None:
    return cast(GlobalKnowledgeService | None, getattr(request_runtime_state(request), "global_knowledge_service", None))


async def resolve_runtime_host(app: Any) -> RuntimeHost:
    override = cast(RuntimeHostProvider | None, app.dependency_overrides.get(get_runtime_host))
    if override is None:
        return RuntimeHost.create()

    host = override()
    if inspect.isawaitable(host):
        return await host
    return host
