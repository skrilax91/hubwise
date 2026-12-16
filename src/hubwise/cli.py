"""The ``hubwise`` command."""

import argparse
import os
import sys
from collections.abc import Iterable, Sequence, Set
from dataclasses import replace
from pathlib import Path

import msgspec

from hubwise._core.operation import segment
from hubwise._core.version import DEFAULT_API_VERSION
from hubwise.client import Client
from hubwise.codegen import HEADER, STANDARD_NAMES, ObjectSource, class_name, render
from hubwise.errors import HubwiseError, PermissionDeniedError
from hubwise.models.schema import PropertyDefinition

__all__ = ["main"]

_DESCRIPTION = """\
Write Python models from the properties of a HubSpot account.

Set the access token in the HUBSPOT_TOKEN environment variable. It is only used to read.
"""
_EXAMPLES = """\
examples:
  hubwise models --output models.py
  hubwise models contacts deals --include hs_lead_status
  hubwise models contacts Car=2-1234567
"""
_SCHEMAS = f"/crm-object-schemas/{DEFAULT_API_VERSION}/schemas"
_SCOPE = "crm.schemas.custom.read"
_DEFAULT_TYPES = ("contacts", "companies", "deals", "tickets")


class _Failure(Exception):
    """Something the user can fix."""


class _Labels(msgspec.Struct, kw_only=True):
    singular: str | None = None


class _Schema(msgspec.Struct, rename="camel", kw_only=True):
    name: str
    object_type_id: str
    labels: _Labels = msgspec.field(default_factory=_Labels)


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the command and return its exit code."""
    options = _parser().parse_args(arguments)
    try:
        token = os.environ.get("HUBSPOT_TOKEN")
        if not token:
            raise _Failure("set the HUBSPOT_TOKEN environment variable to an access token of the account")
        with Client(token) as hs:
            _generate(hs, options)
    except (_Failure, HubwiseError, OSError) as error:
        print(f"hubwise: {error}", file=sys.stderr)
        return 1
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hubwise", description="Tools for the hubwise library.")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    models = commands.add_parser(
        "models",
        help="write Python models from the properties of an account",
        description=_DESCRIPTION,
        epilog=_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    models.add_argument(
        "types",
        nargs="*",
        metavar="TYPE",
        help="object type, such as contacts or 2-1234567, or NAME=TYPE to choose the name of the class "
        "(default: contacts, companies, deals, tickets and all custom objects)",
    )
    models.add_argument("-o", "--output", type=Path, metavar="FILE", help="file to write (default: standard output)")
    models.add_argument(
        "-i",
        "--include",
        action="append",
        default=[],
        metavar="PROPERTY",
        help="also declare this HubSpot property, can be repeated (default: custom properties only)",
    )
    models.add_argument("--all", action="store_true", help="declare all HubSpot properties, except hidden ones")
    models.add_argument("--no-enums", action="store_true", help="use str for the properties with choices")
    return parser


def _generate(hs: Client, options: argparse.Namespace) -> None:
    output: Path | None = options.output
    if output is not None:
        _check_replaceable(output)
    sources = _explicit(hs, options.types) if options.types else _discover(hs)
    wanted = frozenset(options.include)
    if unknown := wanted - {item.name for source in sources for item in source.properties}:
        raise _Failure(f"no object has this property: {', '.join(sorted(unknown))}")

    sources = [
        replace(source, properties=[item for item in source.properties if _is_selected(item, wanted, options.all)])
        for source in sources
    ]
    if empty := [source.name for source in sources if not source.properties]:
        _note(f"no custom property on {', '.join(empty)}: add some from HubSpot with --include or --all")
    code = render(sources, enums=not options.no_enums)
    if output is None:
        sys.stdout.write(code)
    else:
        output.write_text(code, encoding="utf-8", newline="\n")
        _note(f"wrote {output}: {', '.join(source.name for source in sources)}")


def _check_replaceable(output: Path) -> None:
    if output.exists() and not output.read_text(encoding="utf-8", errors="replace").startswith(HEADER):
        raise _Failure(f"{output} was not written by this command: choose another file, or delete it first")


def _is_selected(item: PropertyDefinition, wanted: Set[str], everything: bool) -> bool:
    return item.name in wanted or not item.hubspot_defined or (everything and not item.hidden)


def _discover(hs: Client) -> list[ObjectSource]:
    """Read everything the token gives access to."""
    sources: list[ObjectSource] = []
    for object_type in _DEFAULT_TYPES:
        try:
            sources.append(_read(hs, STANDARD_NAMES[object_type], object_type))
        except PermissionDeniedError:
            _note(f"skipped {object_type}: the token has no access to them")
    try:
        schemas = msgspec.convert(hs.request("GET", _SCHEMAS)["results"], list[_Schema])
    except PermissionDeniedError:
        _note(f"skipped custom objects: the token needs the scope {_SCOPE}")
        schemas = []
    sources += [_read_custom(hs, schema) for schema in sorted(schemas, key=lambda schema: schema.name)]
    if not sources:
        raise _Failure("the token has no access to any object")
    return sources


def _explicit(hs: Client, types: Iterable[str]) -> list[ObjectSource]:
    sources: list[ObjectSource] = []
    for argument in types:
        name, separator, object_type = argument.rpartition("=")
        if separator and not (name.isidentifier() and object_type):
            raise _Failure(f"{argument!r} is not valid, write it like Car=2-1234567")
        if object_type in STANDARD_NAMES:
            sources.append(_read(hs, name or STANDARD_NAMES[object_type], object_type))
            continue
        try:
            schema = msgspec.convert(hs.request("GET", f"{_SCHEMAS}/{segment(object_type)}"), _Schema)
        except PermissionDeniedError as error:
            if not name:
                raise _Failure(
                    f"the token needs the scope {_SCOPE} to find the name of {object_type}. "
                    f"You can also choose it: MyObject={object_type}"
                ) from error
            sources.append(_read(hs, name, object_type))
        else:
            sources.append(_read_custom(hs, schema, name))
    return sources


def _read_custom(hs: Client, schema: _Schema, name: str = "") -> ObjectSource:
    # HubSpot also accepts "p_" and the name, but fails to find it at times, at least after a creation.
    return _read(hs, name or class_name(schema.name), schema.object_type_id, schema.labels.singular or schema.name)


def _read(hs: Client, name: str, object_type: str, label: str = "") -> ObjectSource:
    return ObjectSource(name=name, object_type=object_type, label=label, properties=hs.properties.list(object_type))


def _note(message: str) -> None:
    print(f"hubwise: {message}", file=sys.stderr)
