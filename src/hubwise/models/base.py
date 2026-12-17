"""Typed CRM records with change tracking."""

import annotationlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, get_args, get_origin, overload, override

from hubwise.errors import PropertyDecodeError
from hubwise.models.codecs import Codec, codec_for
from hubwise.models.filters import Condition, Filter, Sort

if TYPE_CHECKING:
    from hubwise._core.wire import Record, Version

__all__ = ["CrmObject", "ObjectRef", "ObjectType", "Prop", "PropertyVersion"]

type ObjectType = type[CrmObject] | str


@dataclass(frozen=True, slots=True)
class ObjectRef:
    """Points to a CRM record without loading it."""

    object_type: str
    id: str


class Prop[T]:
    """A HubSpot property declared on a model.

    On an instance it reads and writes a value. On the class it builds search filters.
    """

    def __init__(self, name: str = "") -> None:
        self.name = name
        # The model that declares the property.
        self.owner: type[CrmObject] | None = None
        self._codec: Codec | None = None

    def _bind(self, owner: type[CrmObject], attribute: str, type_: Any) -> None:
        self.owner = owner
        self.name = self.name or attribute
        self._codec = codec_for(type_)

    @property
    def codec(self) -> Codec:
        if self._codec is None:
            raise TypeError("a property must be declared in a CrmObject class, with a Prop[...] annotation")
        return self._codec

    @overload
    def __get__(self, instance: None, owner: type[CrmObject]) -> Self: ...
    @overload
    def __get__(self, instance: CrmObject, owner: type[CrmObject]) -> T | None: ...
    def __get__(self, instance: CrmObject | None, owner: type[CrmObject]) -> Self | T | None:
        if instance is None:
            return self
        return self._decode(instance[self.name], owner)

    def _decode(self, raw: str | None, owner: type[CrmObject]) -> T | None:
        if not raw:
            return None
        try:
            return cast("T", self.codec.decode(raw))
        except (ValueError, ArithmeticError) as exc:
            raise PropertyDecodeError(f"{owner.__name__}: cannot read property {self.name!r}: {exc}") from exc

    def __set__(self, instance: CrmObject, value: T | None) -> None:
        if value is None:
            instance[self.name] = None
        elif not instance._restore(self.name, lambda raw: self.codec.decode(raw) == value):
            instance[self.name] = self.codec.encode(value)

    __hash__ = object.__hash__

    @override
    def __eq__(self, other: T) -> Filter:  # type: ignore[override]
        return self._compare("EQ", other)

    @override
    def __ne__(self, other: T) -> Filter:  # type: ignore[override]
        return self._compare("NEQ", other)

    def __lt__(self, other: T) -> Filter:
        return self._compare("LT", other)

    def __le__(self, other: T) -> Filter:
        return self._compare("LTE", other)

    def __gt__(self, other: T) -> Filter:
        return self._compare("GT", other)

    def __ge__(self, other: T) -> Filter:
        return self._compare("GTE", other)

    def between(self, low: T, high: T) -> Filter:
        """Match values from ``low`` to ``high``, both included."""
        encode = self.codec.encode
        return self._filter("BETWEEN", value=encode(low), high_value=encode(high))

    def in_(self, values: Iterable[T]) -> Filter:
        """Match any of ``values``. For text properties, HubSpot requires them in lowercase."""
        return self._filter("IN", values=self._encode_all(values))

    def not_in(self, values: Iterable[T]) -> Filter:
        """Match none of ``values``. For text properties, HubSpot requires them in lowercase."""
        return self._filter("NOT_IN", values=self._encode_all(values))

    def is_known(self) -> Filter:
        """Match records that have a value."""
        return self._filter("HAS_PROPERTY")

    def is_unknown(self) -> Filter:
        """Match records that have no value."""
        return self._filter("NOT_HAS_PROPERTY")

    def contains(self, token: str) -> Filter:
        """Match a word. ``*`` is a wildcard, as in ``*@example.com``."""
        return self._filter("CONTAINS_TOKEN", value=token)

    def not_contains(self, token: str) -> Filter:
        """Exclude a word. ``*`` is a wildcard."""
        return self._filter("NOT_CONTAINS_TOKEN", value=token)

    def asc(self) -> Sort:
        """Sort by this property, lowest first."""
        return Sort(self.name, "ASCENDING")

    def desc(self) -> Sort:
        """Sort by this property, highest first."""
        return Sort(self.name, "DESCENDING")

    def _encode_all(self, values: Iterable[T]) -> tuple[str, ...]:
        encoded = tuple(self.codec.encode(value) for value in values)
        if not encoded:
            raise ValueError("at least one value is required")
        return encoded

    def _compare(self, operator: str, value: T) -> Filter:
        if value is None:
            raise TypeError("compare with is_known() or is_unknown() instead of None")
        return self._filter(operator, value=self.codec.encode(value))

    def _filter(
        self,
        operator: str,
        *,
        value: str | None = None,
        high_value: str | None = None,
        values: tuple[str, ...] | None = None,
    ) -> Filter:
        return Filter(((Condition(self.name, operator, value, high_value, values),),))


@dataclass(frozen=True, slots=True, kw_only=True)
class PropertyVersion[T]:
    """A value that a property had, from ``changed_at`` until the next version.

    ``source`` tells what wrote it, such as ``CRM_UI`` or ``INTEGRATION``, and ``user_id`` who did, when
    HubSpot knows. ``raw`` is the text stored by HubSpot.
    """

    raw: str | None
    changed_at: datetime
    source: str | None = None
    source_id: str | None = None
    source_label: str | None = None
    user_id: int | None = None
    _read: Callable[[str | None], T | None] = field(repr=False, compare=False)

    @property
    def value(self) -> T | None:
        """The value, with the type of the property.

        It is decoded when you read it, as old values may not match the current type.
        """
        return self._read(self.raw)


class CrmObject:
    """Base class of CRM records.

    Declare the properties you need. They are the only ones requested from HubSpot::

        class Car(CrmObject, object_type="cars"):
            plate: Prop[str]
            seats: Prop[int] = Prop("number_of_seats")

    Attributes never trigger a request. Changes are recorded and sent by ``update``.
    """

    object_type: ClassVar[str] = ""
    _props: ClassVar[Mapping[str, Prop[Any]]] = MappingProxyType({})

    id: str | None
    created_at: datetime | None
    updated_at: datetime | None
    archived: bool
    _values: dict[str, str | None]
    _changes: dict[str, str | None]
    _history: Mapping[str, Sequence[Version]]

    def __init_subclass__(cls, *, object_type: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if object_type is not None:
            cls.object_type = object_type
        own: dict[str, Prop[Any]] = {}
        for attribute, annotation in annotationlib.get_annotations(cls, eval_str=True).items():
            origin: object = get_origin(annotation)
            if origin is not Prop:
                continue
            if attribute in RESERVED:
                raise TypeError(
                    f"{attribute!r} is reserved, declare it as: other_name: Prop[...] = Prop({attribute!r})"
                )
            declared = cls.__dict__.get(attribute)
            prop: Prop[Any] = declared if isinstance(declared, Prop) else Prop()
            prop._bind(cls, attribute, *get_args(annotation))
            setattr(cls, attribute, prop)
            own[attribute] = prop
        cls._props = MappingProxyType({**cls._props, **own})

    def __init__(self, *, id: str | None = None, **properties: Any) -> None:
        self._reset(id)
        for attribute, value in properties.items():
            if attribute not in self._props:
                raise TypeError(f"{type(self).__name__} has no property {attribute!r}")
            setattr(self, attribute, value)

    def _reset(self, id: str | None) -> None:
        self.id = id
        self.created_at = None
        self.updated_at = None
        self.archived = False
        self._values = {}
        self._changes = {}
        self._history = {}

    @classmethod
    def property_names(cls) -> tuple[str, ...]:
        """Names of the HubSpot properties this model requests."""
        return tuple(dict.fromkeys(prop.name for prop in cls._props.values()))

    @property
    def ref(self) -> ObjectRef:
        """A reference to this record, which must have an ID."""
        if self.id is None:
            raise ValueError(f"this {type(self).__name__} has no id yet")
        return ObjectRef(self.object_type, self.id)

    @property
    def properties(self) -> Mapping[str, str | None]:
        """Raw values by HubSpot property name, pending changes included."""
        return MappingProxyType({**self._values, **self._changes})

    @property
    def changes(self) -> Mapping[str, str | None]:
        """Raw values that have not been sent to HubSpot yet."""
        return MappingProxyType(dict(self._changes))

    @overload
    def history[T](self, prop: Prop[T]) -> tuple[PropertyVersion[T], ...]: ...
    @overload
    def history(self, prop: str) -> tuple[PropertyVersion[str], ...]: ...
    def history(self, prop: Prop[Any] | str) -> tuple[PropertyVersion[Any], ...]:
        """Every value a property had, latest first.

        It must have been requested with ``hs.objects(..., history=[...])``, and is dropped by an update.
        """
        name = prop if isinstance(prop, str) else prop.name
        if name not in self._history:
            raise ValueError(f"the history of {name!r} was not read: request it with hs.objects(..., history=[...])")
        read: Callable[[str | None], Any] = (
            (lambda raw: raw or None) if isinstance(prop, str) else (lambda raw: prop._decode(raw, type(self)))
        )
        return tuple(
            PropertyVersion(
                raw=version.value,
                changed_at=version.timestamp,
                source=version.source_type,
                source_id=version.source_id,
                source_label=version.source_label,
                user_id=None if version.updated_by_user_id is None else int(version.updated_by_user_id),
                _read=read,
            )
            for version in self._history[name]
        )

    def __getitem__(self, name: str) -> str | None:
        """Read a raw value by HubSpot property name, declared on the model or not."""
        return self._changes[name] if name in self._changes else self._values.get(name)

    def __setitem__(self, name: str, value: str | None) -> None:
        """Write a raw value by HubSpot property name, declared on the model or not."""
        if name in self._values and (self._values[name] or None) == (value or None):
            self._changes.pop(name, None)
        else:
            self._changes[name] = value

    def _restore(self, name: str, matches: Callable[[str], bool]) -> bool:
        """Drop the pending change if the stored value already matches, even written differently."""
        stored = self._values.get(name)
        try:
            same = bool(stored) and matches(stored or "")
        except ValueError, ArithmeticError:
            return False
        if same:
            self._changes.pop(name, None)
        return same

    @override
    def __repr__(self) -> str:
        return f"<{type(self).__name__} id={self.id!r} changes={sorted(self._changes)}>"

    @classmethod
    def _from_record(cls, record: Record) -> Self:
        instance = cls.__new__(cls)
        instance._reset(record.id)
        instance._absorb(record, {})
        return instance

    def _absorb(self, record: Record, sent: Mapping[str, str | None]) -> None:
        """Take the state returned by HubSpot, keeping changes made since ``sent`` was read."""
        self.id = record.id
        self.created_at = record.created_at
        self.updated_at = record.updated_at
        self.archived = record.archived
        self._history = record.properties_with_history
        self._values.update(sent)
        self._values.update(record.properties)
        for name, value in sent.items():
            if name in self._changes and self._changes[name] == value:
                del self._changes[name]


RESERVED = frozenset(
    {
        "archived",
        "changes",
        "created_at",
        "history",
        "id",
        "object_type",
        "properties",
        "property_names",
        "ref",
        "updated_at",
    }
)


def type_name(object_type: ObjectType) -> str:
    """Return the name HubSpot uses for an object type, given by name or by model."""
    return object_type if isinstance(object_type, str) else object_type.object_type


def property_names(properties: Iterable[Prop[Any] | str]) -> tuple[str, ...]:
    """Return the HubSpot names of properties, given by name or by model attribute."""
    if isinstance(properties, str):
        # HubSpot ignores unknown names, so the mistake would go unnoticed.
        raise TypeError("properties must be a list of names, not a single one")
    return tuple(dict.fromkeys(item if isinstance(item, str) else item.name for item in properties))


def encode_changes(changes: Mapping[str, str | None]) -> dict[str, str]:
    """HubSpot clears a property when it receives an empty string."""
    return {name: value or "" for name, value in changes.items()}
