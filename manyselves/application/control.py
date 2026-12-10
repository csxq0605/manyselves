import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from threading import RLock

Clock = Callable[[], datetime]


class ControlLeaseError(RuntimeError):
    code: str


class ControlLeaseHeld(ControlLeaseError):  # noqa: N818 - locked application error name
    code = "CONTROL_LEASE_HELD"

    def __init__(self, controller_client_id: str) -> None:
        super().__init__(f"Runtime control is held by client {controller_client_id}")
        self.controller_client_id = controller_client_id


class ControlLeaseRequired(ControlLeaseError):  # noqa: N818 - locked application error name
    code = "CONTROL_LEASE_REQUIRED"

    def __init__(self) -> None:
        super().__init__("A valid runtime control lease is required")


@dataclass(frozen=True, slots=True)
class ControlLease:
    client_id: str
    actor_id: str
    token: str = field(repr=False)
    expires_at: datetime


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _tokens_equal(left: str, right: str) -> bool:
    return secrets.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


class ControlLeaseService:
    def __init__(self, *, clock: Clock = _utc_now, ttl: timedelta = timedelta(seconds=30)) -> None:
        if ttl <= timedelta(0):
            raise ValueError("Control lease TTL must be positive")
        self._clock = clock
        self._ttl = ttl
        self._current: ControlLease | None = None
        self._lock = RLock()

    @property
    def current_controller_client_id(self) -> str | None:
        with self._lock:
            current = self._unexpired_current()
            return None if current is None else current.client_id

    def acquire(self, *, client_id: str, actor_id: str, lease_token: str | None = None) -> ControlLease:
        with self._lock:
            current = self._unexpired_current()
            now = self._clock()
            if current is not None:
                if current.client_id != client_id:
                    raise ControlLeaseHeld(current.client_id)
                token_matches = lease_token is not None and _tokens_equal(current.token, lease_token)
                if current.actor_id != actor_id or not token_matches:
                    raise ControlLeaseRequired()
                renewed = replace(current, expires_at=now + self._ttl)
                self._current = renewed
                return renewed

            lease = ControlLease(client_id=client_id, actor_id=actor_id, token=secrets.token_urlsafe(32), expires_at=now + self._ttl)
            self._current = lease
            return lease

    def require(self, token: str) -> ControlLease:
        with self._lock:
            current = self._unexpired_current()
            if current is None or not token or not _tokens_equal(current.token, token):
                raise ControlLeaseRequired()
            return current

    def heartbeat(self, token: str) -> ControlLease:
        with self._lock:
            current = self.require(token)
            renewed = replace(current, expires_at=self._clock() + self._ttl)
            self._current = renewed
            return renewed

    def release(self, token: str) -> None:
        with self._lock:
            self.require(token)
            self._current = None

    def _unexpired_current(self) -> ControlLease | None:
        with self._lock:
            current = self._current
            if current is not None and current.expires_at <= self._clock():
                self._current = None
                return None
            return current
