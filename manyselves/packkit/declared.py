"""What the decorators share: a function, its id, where it is, its signature."""

from __future__ import annotations

import inspect
import re
import typing
from collections.abc import Callable
from functools import cached_property
from typing import Any

from .errors import PackDefinitionError, Site, site_of

ID = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
_MISSING = inspect.Parameter.empty


def kebab(name: str) -> str:
    return re.sub(r"_+", "-", name.strip("_")).lower()


class Declared:
    """A decorated function: a step, a model step, a Tool or a flow."""

    kind = "declared"

    def __init__(self, fn: Callable[..., Any], *, id: str | None) -> None:  # noqa: A002 - the definition id
        self.fn = fn
        self.id = id or kebab(fn.__name__)
        self.site: Site = site_of(fn)
        self.__doc__ = fn.__doc__
        self.__name__ = fn.__name__
        self.__qualname__ = getattr(fn, "__qualname__", fn.__name__)
        self.__module__ = fn.__module__
        self.__wrapped__ = fn

    def __repr__(self) -> str:
        return f"<{self.kind} {self.id}>"

    @cached_property
    def hints(self) -> dict[str, Any]:
        try:
            return typing.get_type_hints(self.fn, include_extras=False)
        except Exception as exc:  # noqa: BLE001 - reported as a definition problem
            raise PackDefinitionError(
                "PK002", f"{self.id} 的类型注解解析不了：{exc}", self.site,
                "注解里用到的类型要能从函数所在模块导入。",
            ) from exc

    @cached_property
    def signature(self) -> inspect.Signature:
        return inspect.signature(self.fn)

    @property
    def wants_ctx(self) -> bool:
        return "ctx" in self.signature.parameters

    @cached_property
    def params(self) -> dict[str, Any]:
        """Parameter name -> annotation, without ``ctx``; a missing annotation is PK002."""

        found: dict[str, Any] = {}
        for name, parameter in self.signature.parameters.items():
            if name == "ctx":
                continue
            if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
                raise PackDefinitionError("PK002", f"{self.id} 不能用 *args / **kwargs 参数", self.site)
            if name not in self.hints:
                raise PackDefinitionError(
                    "PK002", f"{self.id} 的参数 {name} 没有类型注解", self.site,
                    "每个参数都要写类型（ctx 除外）：它就是这一步的输入契约。",
                )
            found[name] = self.hints[name]
        return found

    def defaults(self) -> dict[str, Any]:
        return {
            name: parameter.default
            for name, parameter in self.signature.parameters.items()
            if parameter.default is not _MISSING and name != "ctx"
        }

    @property
    def returns(self) -> Any:
        if "return" not in self.hints:
            return _MISSING
        return self.hints["return"]

    @property
    def description(self) -> str:
        doc = inspect.getdoc(self.fn) or ""
        return doc.strip().splitlines()[0] if doc.strip() else self.id

    @property
    def doc_body(self) -> str:
        doc = inspect.getdoc(self.fn) or ""
        lines = doc.strip().splitlines()
        return "\n".join(lines[1:]).strip()


def missing(annotation: Any) -> bool:
    return annotation is _MISSING


__all__ = ["ID", "Declared", "kebab", "missing"]
