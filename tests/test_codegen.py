import sys
from types import ModuleType
from typing import Any

import pytest

from hubwise import Contact, Deal, PropertyDefinition, PropertyOption
from hubwise.codegen import HEADER, ObjectSource, class_name, render


def prop(name: str, type: str = "string", field_type: str = "text", label: str = "") -> PropertyDefinition:
    return PropertyDefinition(name=name, label=label or name, type=type, field_type=field_type, group_name="g")


def choice(name: str, *options: tuple[str, str], field_type: str = "select") -> PropertyDefinition:
    return PropertyDefinition(
        name=name,
        label=name,
        type="enumeration",
        field_type=field_type,
        group_name="g",
        options=tuple(PropertyOption(value=value, label=label) for value, label in options),
    )


def load(code: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    module = ModuleType("generated")
    monkeypatch.setitem(sys.modules, "generated", module)
    exec(compile(code, "generated.py", "exec"), module.__dict__)
    return module


def source(*properties: PropertyDefinition, name: str = "Car", object_type: str = "2-1") -> ObjectSource:
    return ObjectSource(name=name, object_type=object_type, properties=properties)


def test_generated_module() -> None:
    contact = ObjectSource(
        name="Contact",
        object_type="contacts",
        properties=[
            prop("score", "number", "number", "Lead score"),
            prop("email"),
            prop("birthday", "date", "date", "Birthday"),
            choice("color", ("red", "Red"), ("blue", "Bleu nuit"), field_type="radio"),
        ],
    )
    car = ObjectSource(
        name="Car",
        object_type="2-1",
        label="Company car",
        properties=[choice("options", ("gps", "GPS"), field_type="checkbox"), prop("1st_owner", label="First owner")],
    )
    assert (
        render([contact, car])
        == f'''\
{HEADER}

from datetime import date
from decimal import Decimal
from enum import StrEnum

import hubwise
from hubwise import CrmObject, Prop


class ContactColor(StrEnum):
    RED = "red"
    BLUE = "blue"  # Bleu nuit


class Contact(hubwise.Contact):
    """The contacts of the account."""

    birthday: Prop[date]
    color: Prop[ContactColor]
    score: Prop[Decimal]  # Lead score


class CarOptions(StrEnum):
    GPS = "gps"


class Car(CrmObject, object_type="2-1"):
    """Company car"""

    property_1st_owner: Prop[str] = Prop("1st_owner")  # First owner
    options: Prop[list[CarOptions]]
'''
    )


def test_generated_models_work(monkeypatch: pytest.MonkeyPatch) -> None:
    code = render([source(choice("fuel", ("petrol", "Petrol")), name="Contact", object_type="contacts")])
    module = load(code, monkeypatch)
    contact = module.Contact(email="a@b.c", fuel=module.ContactFuel.PETROL)
    assert isinstance(contact, Contact)
    assert contact.changes == {"email": "a@b.c", "fuel": "petrol"}


@pytest.mark.parametrize(
    ("definition", "expected"),
    [
        (prop("x"), "str"),
        (prop("x", "phone_number", "phonenumber"), "str"),
        (prop("x", "json"), "str"),
        (prop("x", "bool", "booleancheckbox"), "bool"),
        (prop("x", "datetime", "date"), "datetime"),
        (prop("x", "number", "calculation_equation"), "Decimal"),
        (choice("x", ("true", "Yes"), ("false", "No"), field_type="booleancheckbox"), "bool"),
        (choice("x"), "str"),
        (choice("x", field_type="checkbox"), "list[str]"),
        (choice("x", ("a", "A"), field_type="calculation_rollup"), "str"),
        (choice("x", ("a", "A")), "CarX"),
    ],
)
def test_types(definition: PropertyDefinition, expected: str) -> None:
    assert f"    x: Prop[{expected}]\n" in render([source(definition)])


def test_without_enums() -> None:
    code = render([source(choice("a", ("x", "X")), choice("b", ("x", "X"), field_type="checkbox"))], enums=False)
    assert "a: Prop[str]" in code
    assert "b: Prop[list[str]]" in code
    assert "Enum" not in code


def test_names_that_python_or_hubwise_use(monkeypatch: pytest.MonkeyPatch) -> None:
    names = ["class", "id", "date", "list", "changes", "_x", "__y", "a-b", "a_b", "été", "name", "9"]
    definitions = [prop(name, "date", "date") for name in names]
    module = load(render([source(*definitions, name="Deal", object_type="deals")]), monkeypatch)
    assert issubclass(module.Deal, Deal)
    props = {item.name: attribute for attribute, item in module.Deal._props.items() if item.name in names}
    assert props == {
        "class": "class_",
        "id": "id_",
        "date": "date_",
        "list": "list_",
        "changes": "changes_",
        "_x": "x",
        "__y": "y",
        "a-b": "a_b",
        "a_b": "a_b_",
        "été": "ete",
        "name": "name_",  # Deal.name is the property "dealname".
        "9": "property_9",
    }


def test_object_type_can_come_from_the_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    module = load(render([source(prop("plate"))]), monkeypatch)
    car: Any = type("Car", (module.Car,), {}, object_type="2-99")
    assert car(id="1").ref.object_type == "2-99"
    assert car.property_names() == ("plate",)
    assert module.Car.object_type == "2-1"


def test_class_names_do_not_collide(monkeypatch: pytest.MonkeyPatch) -> None:
    sources = [
        source(choice("b", ("x", "X")), name="A", object_type="2-1"),
        source(name="AB", object_type="2-2"),
        source(name="Prop", object_type="2-3"),
        source(name="A", object_type="2-4"),
    ]
    module = load(render(sources), monkeypatch)
    types = {name: getattr(module, name).object_type for name in ("A", "AB", "Prop_", "A_")}
    assert types == {"A": "2-1", "AB": "2-2", "Prop_": "2-3", "A_": "2-4"}


def test_choice_names(monkeypatch: pytest.MonkeyPatch) -> None:
    options = [
        ("in progress", "x"),
        ("IN_PROGRESS", "x"),
        ("closedWon", "x"),
        ("123", "Négocié !"),
        ("456", "789"),
        ("+", "-"),
        ("", "empty"),
        ("日本", "Japan"),
    ]
    module = load(render([source(choice("x", *options))]), monkeypatch)
    assert {member.name: member.value for member in module.CarX} == {
        "IN_PROGRESS": "in progress",
        "IN_PROGRESS_": "IN_PROGRESS",
        "CLOSED_WON": "closedWon",
        "NEGOCIE": "123",
        "OPTION_456": "456",
        "OPTION_": "+",
        "日本": "日本",
    }


@pytest.mark.parametrize("separator", ["\n", "\r", "\x0c", "\x85", chr(0x2028), "\0"])
def test_texts_cannot_inject_code(separator: str, monkeypatch: pytest.MonkeyPatch) -> None:
    attack = f'"""{separator}raise SystemExit("injected")\\'
    definition = PropertyDefinition(
        name=attack,
        label=attack,
        type="enumeration",
        field_type="select",
        group_name="g",
        options=(PropertyOption(value=attack, label=attack),),
    )
    code = render([ObjectSource(name="Car", object_type=attack, label=attack, properties=[definition])])
    module = load(code, monkeypatch)
    assert module.Car.object_type == attack
    assert module.Car.property_names() == (attack,)
    assert [member.value for member in module.CarRaiseSystemExitInjected] == [attack]


def test_lines_stay_short() -> None:
    long = "word " * 60
    code = render(
        [source(choice("x", ("a", long), (long[:100], "b")), prop("y", label=long), prop("z" * 100, label=long))]
    )
    assert max(map(len, code.splitlines())) <= 120
    assert "y: Prop[str]  # word word" in code
    assert "..." in code


@pytest.mark.parametrize(
    ("text", "expected"),
    [("company car", "CompanyCar"), ("line_items", "LineItems"), ("2 wheels", "Object2Wheels"), ("", "Object")],
)
def test_class_name(text: str, expected: str) -> None:
    assert class_name(text) == expected
