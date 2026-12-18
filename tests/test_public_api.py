"""The public API, compared with the record in ``public_api.txt``.

A difference fails the test, so that no change to the public API goes unnoticed. After an intended change, run
``uv run python tests/test_public_api.py`` to update the record, and say it in the changelog.
"""

import dataclasses
import inspect
import sys
from annotationlib import Format
from pathlib import Path
from typing import Any, TypeAliasType, is_typeddict

import msgspec

import hubwise
from hubwise import AsyncClient, Client, Contact

RECORD = Path(__file__).with_name("public_api.txt")


def describe() -> str:
    """One line per public name, attribute and method, sorted, with signatures and types."""
    lines: list[str] = []
    for name in hubwise.__all__:
        lines += _describe(name, getattr(hubwise, name))
    for client in (Client("x"), AsyncClient("x")):
        lines += _resources(type(client).__name__, client)
        lines += _resources(f"{type(client).__name__}.objects()", client.objects(Contact))
    return "\n".join(sorted(set(lines))) + "\n"


def _describe(path: str, value: Any) -> list[str]:
    if isinstance(value, TypeAliasType):
        return [f"{path} = {value.__value__}"]
    if not isinstance(value, type):
        if callable(value):
            return [f"{path}{_signature(value)}"]
        return [f"{path} = {value!r}"]
    lines = [f"{path}: {_kind(value)}({', '.join(base.__name__ for base in value.__bases__)})"]
    if is_typeddict(value):
        keys = inspect.get_annotations(value, format=Format.STRING)
        return lines + [f"{path}.{key}: {annotation}" for key, annotation in keys.items()]
    fields = _fields(value)
    lines += [f"{path}.{field}" for field in fields]
    for member, attribute in inspect.getmembers(value):
        if member.startswith("_") and (member != "__init__" or fields):
            continue
        owner = next((base for base in value.__mro__ if member in vars(base)), object)
        if not owner.__module__.startswith("hubwise"):
            continue
        if isinstance(inspect.getattr_static(value, member), property):
            lines.append(f"{path}.{member}: property")
        elif callable(attribute) and not isinstance(attribute, type):
            lines.append(f"{path}.{member}{_signature(attribute)}")
    return lines


def _resources(path: str, resource: object) -> list[str]:
    """The methods of a resource, and the resources it holds, such as ``hs.email.subscriptions``."""
    lines = [f"{path}: {type(resource).__name__}"]
    for member, attribute in inspect.getmembers(type(resource)):
        if not member.startswith("_") and callable(attribute):
            lines.append(f"{path}.{member}{_signature(attribute)}")
    for member, attribute in vars(resource).items():
        if not member.startswith("_") and type(attribute).__module__.startswith("hubwise."):
            lines += _resources(f"{path}.{member}", attribute)
        elif not member.startswith("_"):
            lines.append(f"{path}.{member}: {type(attribute).__name__}")
    return lines


def _fields(value: type) -> list[str]:
    """Fields of a dataclass or a struct, which make their constructor: a new one without a default breaks code."""
    annotations = inspect.get_annotations(value, format=Format.STRING)
    if dataclasses.is_dataclass(value):
        return [
            f"{field.name}: {annotations.get(field.name, '?')}{_default(field)}"
            for field in dataclasses.fields(value)
            if field.init
        ]
    if issubclass(value, msgspec.Struct):
        names = value.__struct_fields__
        optional = set(names[len(names) - len(value.__struct_defaults__) :])
        return [
            f"{name}: {annotations.get(name, '?')}{' = ...' if name in optional else ''}"
            for name in names
            if not name.startswith("_")
        ]
    return []


def _default(field: dataclasses.Field[Any]) -> str:
    has_default = field.default is not dataclasses.MISSING or field.default_factory is not dataclasses.MISSING
    return " = ..." if has_default else ""


def _kind(value: type) -> str:
    if issubclass(value, BaseException):
        return "exception"
    return "class"


def _signature(function: Any) -> str:
    try:
        return str(inspect.signature(function, annotation_format=Format.STRING))
    except ValueError:
        return "(...)"


def test_public_api_is_unchanged() -> None:
    assert describe() == RECORD.read_text(), (
        "the public API changed: if it is intended, run `uv run python tests/test_public_api.py`, "
        "and say it in the changelog"
    )


if __name__ == "__main__":
    RECORD.write_text(describe())
    sys.stdout.write(f"updated {RECORD}\n")
