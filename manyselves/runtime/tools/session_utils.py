from __future__ import annotations

from typing import Callable

from loguru import logger

SessionIdResolver = Callable[[], str | None]


def resolve_session_id(resolver: SessionIdResolver | None) -> str | None:
    if callable(resolver):
        try:
            return resolver()
        except Exception as e:
            logger.debug("session_id_resolver raised; ignoring: {}", e)
            return None
    return None
