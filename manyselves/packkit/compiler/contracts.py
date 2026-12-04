"""Python types -> contract definitions.

- a module-level ``BaseModel`` subclass: ``adapter: pydantic_json`` (checked
  by the model, kept in the flow state as JSON data); id from
  ``__contract__`` or the class name in kebab case;
- ``LegacySchema("id")``: the existing contract ``id``, nothing generated;
- ``list[X]``, ``Keyed[X]``, ``X | None``, ``Checked[X]`` and builtins:
  ``adapter: json_schema`` from the type's JSON schema, the id spelled
  from the type (``list-of-question``, ``keyed-finding``...);
- the input of a step with several parameters: an object with one
  property per parameter, ``<step id>--input``.
"""

from __future__ import annotations

import re
import types
import typing
from dataclasses import dataclass, field
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, TypeAdapter, create_model

from manyselves.kernel.definitions import ContractDefinition

from ..errors import PackDefinitionError, Site, site_of
from ..types import Checked, LegacyValue, StoredReference, is_legacy, is_stored

_BUILTIN = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    dict: "object",
    list: "list",
    type(None): "null",
}

LOOSE_OBJECT = "packkit-object"


def _kebab(name: str) -> str:
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name)
    return re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()


def _model_id(model: type[BaseModel]) -> str:
    explicit = model.__dict__.get("__contract__")
    if isinstance(explicit, str) and explicit:
        return explicit
    metadata = getattr(model, "__pydantic_generic_metadata__", None) or {}
    origin = metadata.get("origin")
    if origin is not None:
        args = metadata.get("args") or ()
        return "-".join([_model_id(origin), *(type_id(arg) for arg in args)])
    return _kebab(model.__name__)


def unwrap_optional(annotation: Any) -> tuple[Any, bool]:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(args) == 1 and len(get_args(annotation)) == 2:
            return args[0], True
    return annotation, False


def type_id(annotation: Any) -> str:
    """The contract id a type is checked by."""

    if annotation is Any or annotation is object:
        return "any"
    if is_legacy(annotation):
        return annotation.__contract__
    if annotation in _BUILTIN:
        return _BUILTIN[annotation]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _model_id(annotation)
    inner, optional = unwrap_optional(annotation)
    if optional:
        return f"optional-{type_id(inner)}"
    origin, args = get_origin(annotation), get_args(annotation)
    if origin in (list, tuple, set, frozenset, typing.Sequence):
        return f"list-of-{type_id(args[0]) if args else 'any'}"
    if origin is dict:
        value = args[1] if len(args) == 2 else Any
        return "object" if value is Any else f"keyed-{type_id(value)}"
    if origin is Literal:
        return "literal-" + "-".join(_kebab(str(arg)) for arg in args)
    if origin in (Union, types.UnionType):
        return "-or-".join(type_id(arg) for arg in args)
    return _kebab(getattr(annotation, "__name__", str(annotation)))


def _module_level(model: type) -> bool:
    import importlib

    qualname = getattr(model, "__qualname__", "")
    if "<locals>" in qualname:
        return False
    try:
        module = importlib.import_module(model.__module__)
    except ImportError:
        return False
    target: Any = module
    for part in qualname.split("."):
        target = getattr(target, part, None)
    return target is model


def _schema(annotation: Any) -> dict[str, Any]:
    if annotation is Any or annotation is object:
        return {}
    return TypeAdapter(_pydantic_safe(annotation)).json_schema()


def _pydantic_safe(annotation: Any) -> Any:
    """Legacy markers become Any: the type a schema can be made from."""

    if is_legacy(annotation):
        return Any
    if is_stored(annotation):
        # The flow passes a Stored value by its reference.
        return StoredReference
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is None or not args:
        return annotation
    safe = tuple(_pydantic_safe(arg) for arg in args)
    if origin in (Union, types.UnionType):
        return Union[safe]  # noqa: UP007 - built from a tuple
    if origin is Literal:
        return annotation
    try:
        return origin[safe]
    except TypeError:
        return annotation


@dataclass
class ContractBook:
    """Every contract a pack's types need, with where each came from."""

    version: str
    definitions: dict[str, ContractDefinition] = field(default_factory=dict)
    origins: dict[str, tuple[Any, Site]] = field(default_factory=dict)
    existing: set[str] = field(default_factory=set)

    def of(self, annotation: Any, site: Site | None = None) -> str:
        if annotation is None:
            annotation = type(None)
        contract_id = type_id(annotation)
        if is_legacy(annotation):
            return contract_id
        if contract_id in self.origins:
            previous, previous_site = self.origins[contract_id]
            if previous is not annotation and previous != annotation:
                raise PackDefinitionError(
                    "PK004", f"两个不同的类型都生成契约 {contract_id}（另一处：{previous_site}）",
                    site_of(annotation) if isinstance(annotation, type) else site,
                    "给其中一个类加 __contract__ = \"...\" 换个名字。",
                )
            return contract_id
        if contract_id in self.existing:
            raise PackDefinitionError(
                "PK004", f"类型 {annotation!r} 生成的契约 {contract_id} 和库里或旧 YAML 的契约同名",
                site_of(annotation) if isinstance(annotation, type) else site,
                "给这个类加 __contract__ = \"...\" 换个名字。",
            )
        self.origins[contract_id] = (annotation, site_of(annotation) if isinstance(annotation, type) else (site or Site("<type>", 0)))
        self.definitions[contract_id] = self._definition(contract_id, annotation, site)
        return contract_id

    def _definition(self, contract_id: str, annotation: Any, site: Site | None) -> ContractDefinition:
        description = f"packkit: {getattr(annotation, '__name__', str(annotation))}"
        if is_stored(annotation):
            if not _module_level(annotation):
                raise PackDefinitionError("PK025", f"类型 {annotation.__name__} 不是模块级的类，取回时找不到", site,
                                          "把类挪到模块顶层（types.py）。")
            schema = StoredReference.model_json_schema(by_alias=True)
            schema["title"] = annotation.__name__
            return ContractDefinition.model_validate(
                {
                    "id": contract_id,
                    "version": self.version,
                    "description": f"packkit: {annotation.__name__}, kept in the Run's store (its reference)",
                    "adapter": "json_schema",
                    "schema": schema,
                }
            )
        if (
            isinstance(annotation, type)
            and issubclass(annotation, BaseModel)
            and not getattr(annotation, "__pydantic_generic_metadata__", {}).get("origin")
            and _module_level(annotation)
        ):
            doc = (annotation.__doc__ or "").strip().splitlines()
            return ContractDefinition(
                id=contract_id,
                version=self.version,
                description=doc[0] if doc and doc[0] else description,
                adapter="pydantic_json",
                model=f"{annotation.__module__}:{annotation.__qualname__}",
            )
        if isinstance(annotation, type) and issubclass(annotation, BaseModel) and not getattr(
            annotation, "__pydantic_generic_metadata__", {}
        ).get("origin"):
            raise PackDefinitionError(
                "PK025", f"类型 {annotation.__name__} 不是模块级的类，契约导入不到", site,
                "把类挪到模块顶层（types.py）。",
            )
        return ContractDefinition.model_validate(
            {
                "id": contract_id,
                "version": self.version,
                "description": description,
                "adapter": "json_schema",
                "schema": _schema(annotation),
            }
        )

    def bundle(self, owner: str, params: dict[str, Any]) -> str:
        """``<owner>--input``: one property per parameter."""

        contract_id = f"{owner}--input"
        if contract_id not in self.definitions:
            fields = {name: (_pydantic_safe(annotation), ...) for name, annotation in params.items()}
            model = create_model(contract_id.replace("-", "_"), **fields)  # type: ignore[call-overload]
            schema = model.model_json_schema()
            schema.pop("title", None)
            self.definitions[contract_id] = ContractDefinition.model_validate(
                {
                    "id": contract_id,
                    "version": self.version,
                    "description": f"packkit: the input of {owner}",
                    "adapter": "json_schema",
                    "schema": schema,
                }
            )
            self.origins[contract_id] = (params, Site("<input>", 0))
        return contract_id

    def loose(self) -> str:
        if LOOSE_OBJECT not in self.definitions:
            self.definitions[LOOSE_OBJECT] = ContractDefinition.model_validate(
                {
                    "id": LOOSE_OBJECT,
                    "version": self.version,
                    "description": "packkit: an object passed between generated steps",
                    "adapter": "json_schema",
                    "schema": {"type": "object"},
                }
            )
            self.origins[LOOSE_OBJECT] = (dict, Site("<packkit>", 0))
        return LOOSE_OBJECT


def checked_of(annotation: Any) -> Any:
    return Checked[annotation]  # type: ignore[valid-type]


__all__ = ["ContractBook", "LegacyValue", "checked_of", "type_id", "unwrap_optional"]
