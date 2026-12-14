"""`@tool(...)`: declare a typed tool (INV-10, INV-13).

A tool is an async function `(args, ctx, deps) -> result`, where `args` and `result` are Pydantic
models. The decorator checks at import time that:
- `args` forbids unknown fields, so a model can't smuggle in extra keys;
- no field anywhere in the argument schema is a scope field (`tenant_id`, `principal`, ...).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, get_type_hints

from pydantic import BaseModel, ConfigDict, JsonValue

from financial_docs_copilot.agents.tools.context import SCOPE_FIELDS, ToolContext, ToolDeps
from financial_docs_copilot.domain.access import Role
from financial_docs_copilot.ports.llm import ToolSpec


class ToolArgs(BaseModel):
    """Base for tool arguments: frozen, unknown fields rejected."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ToolResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ToolError(Exception):
    """Raised by a tool for an expected failure. `code` is stable and safe to show."""

    def __init__(self, code: str, *, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


ToolFn = Callable[[Any, ToolContext, ToolDeps], Awaitable[Any]]


def schema_property_names(schema: JsonValue) -> set[str]:
    """Every property name anywhere in a JSON schema, including nested `$defs`."""
    found: set[str] = set()
    if isinstance(schema, dict):
        properties = schema.get("properties")
        if isinstance(properties, dict):
            found.update(properties)
        for value in schema.values():
            found |= schema_property_names(value)
    elif isinstance(schema, list):
        for value in schema:
            found |= schema_property_names(value)
    return found


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    read_only: bool
    min_role: Role
    args_model: type[ToolArgs]
    result_model: type[ToolResult]
    fn: ToolFn

    def spec(self) -> ToolSpec:
        """What the model sees: name, description, argument schema. No scope fields (INV-13)."""
        return ToolSpec(
            name=self.name,
            description=self.description,
            args_schema=self.args_model.model_json_schema(),
        )


def tool(*, name: str, read_only: bool, min_role: Role) -> Callable[[ToolFn], ToolDefinition]:
    def decorate(fn: ToolFn) -> ToolDefinition:
        try:
            hints = get_type_hints(fn)
        except NameError as exc:
            msg = f"tool {name!r}: annotations must name module-level models ({exc})"
            raise TypeError(msg) from None
        args_model = hints.get("args")
        result_model = hints.get("return")
        if not (isinstance(args_model, type) and issubclass(args_model, ToolArgs)):
            msg = f"tool {name!r}: the 'args' parameter must be annotated with a ToolArgs model"
            raise TypeError(msg)
        if not (isinstance(result_model, type) and issubclass(result_model, ToolResult)):
            msg = f"tool {name!r}: the return type must be a ToolResult model"
            raise TypeError(msg)
        if args_model.model_config.get("extra") != "forbid":
            msg = f"tool {name!r}: argument model must forbid extra fields"
            raise TypeError(msg)
        leaked = schema_property_names(args_model.model_json_schema()) & SCOPE_FIELDS
        if leaked:
            msg = f"tool {name!r}: argument schema exposes scope fields {sorted(leaked)} (INV-13)"
            raise TypeError(msg)
        description = (fn.__doc__ or "").strip().split("\n\n")[0] or name
        return ToolDefinition(
            name=name,
            description=description,
            read_only=read_only,
            min_role=min_role,
            args_model=args_model,
            result_model=result_model,
            fn=fn,
        )

    return decorate
