import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from hubwise import Client, cli
from hubwise.codegen import HEADER

from .conftest import FakeHubSpot, reply

FORBIDDEN = {"message": "missing scope", "category": "MISSING_SCOPES"}
CAR = {"name": "car", "objectTypeId": "2-1", "fullyQualifiedName": "p1_car", "labels": {"singular": "Company car"}}


def properties(*names: str, **fields: Any) -> httpx.Response:
    common = {"type": "string", "fieldType": "text", "groupName": "g", "hubspotDefined": False, **fields}
    return reply(json={"results": [{"name": name, "label": name, **common} for name in names]})


@pytest.fixture(autouse=True)
def account(hubspot: FakeHubSpot, monkeypatch: pytest.MonkeyPatch) -> None:
    def connect(token: str) -> Client:
        assert token == "secret"
        return Client(token, http_client=httpx.Client(transport=httpx.MockTransport(hubspot.handle)))

    monkeypatch.setenv("HUBSPOT_TOKEN", "secret")
    monkeypatch.setattr(cli, "Client", connect)


def test_reads_the_whole_account_by_default(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str]) -> None:
    schemas = reply(json={"results": [CAR]})
    hubspot.script(properties("a"), properties("b"), properties("c"), reply(403, FORBIDDEN), schemas, properties("d"))
    assert cli.main(["models"]) == 0
    assert [request.method for request in hubspot.requests] == ["GET"] * 6
    assert hubspot.path(4) == "/crm-object-schemas/2026-09/schemas"
    assert hubspot.path(5) == "/crm/properties/2026-09/2-1"
    output = capsys.readouterr()
    assert "class Contact(hubwise.Contact)" in output.out
    assert 'class Car(CrmObject, object_type="2-1"):\n    """Company car"""' in output.out
    assert "Ticket" not in output.out
    assert "skipped tickets" in output.err


def test_missing_access_to_custom_objects(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str]) -> None:
    hubspot.script(*(properties("a") for _ in range(4)), reply(403, FORBIDDEN))
    assert cli.main(["models"]) == 0
    assert "crm.schemas.custom.read" in capsys.readouterr().err


def test_no_access_at_all(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str]) -> None:
    hubspot.script(*(reply(403, FORBIDDEN) for _ in range(5)))
    assert cli.main(["models"]) == 1
    assert "no access to any object" in capsys.readouterr().err


def test_chosen_types(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str]) -> None:
    hubspot.script(properties("a"), reply(json=CAR), properties("b"), reply(json=CAR), properties("c"))
    assert cli.main(["models", "line_items", "2-1", "Boat=2-1"]) == 0
    assert hubspot.path(1) == "/crm-object-schemas/2026-09/schemas/2-1"
    code = capsys.readouterr().out
    assert 'class LineItem(CrmObject, object_type="line_items")' in code
    assert 'class Car(CrmObject, object_type="2-1")' in code
    assert 'class Boat(CrmObject, object_type="2-1")' in code


def test_custom_object_without_the_scope(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str]) -> None:
    hubspot.script(reply(403, FORBIDDEN))
    assert cli.main(["models", "2-1"]) == 1
    assert "MyObject=2-1" in capsys.readouterr().err
    hubspot.script(reply(403, FORBIDDEN), properties("a"))
    assert cli.main(["models", "Car=2-1"]) == 0
    assert 'class Car(CrmObject, object_type="2-1")' in capsys.readouterr().out


def test_selection_of_hubspot_properties(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str]) -> None:
    def answer(_: httpx.Request) -> httpx.Response:
        common = {"type": "string", "fieldType": "text", "groupName": "g"}
        items = [
            {"name": "custom", "hubspotDefined": False, "hidden": True},
            {"name": "shown", "hubspotDefined": True, "hidden": False},
            {"name": "concealed", "hubspotDefined": True, "hidden": True},
        ]
        return reply(json={"results": [{**common, "label": item["name"], **item} for item in items]})

    def declared(*arguments: str) -> set[str]:
        hubspot.script(answer)
        assert cli.main(["models", "contacts", *arguments]) == 0
        return {line.split(":")[0].strip() for line in capsys.readouterr().out.splitlines() if ": Prop" in line}

    assert declared() == {"custom"}
    assert declared("--all") == {"custom", "shown"}
    assert declared("-i", "concealed") == {"custom", "concealed"}
    hubspot.script(answer)
    assert cli.main(["models", "contacts", "--include", "typo"]) == 1
    assert "typo" in capsys.readouterr().err


def test_file(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    output = tmp_path / "models.py"
    hubspot.script(properties("a"), properties())
    assert cli.main(["models", "contacts", "-o", str(output)]) == 0
    assert "a: Prop[str]" in output.read_text(encoding="utf-8")
    assert cli.main(["models", "contacts", "-o", str(output)]) == 0
    assert output.read_text(encoding="utf-8").startswith(HEADER)
    assert "a: Prop[str]" not in output.read_text(encoding="utf-8")
    captured = capsys.readouterr()
    assert not captured.out
    assert "no custom property on Contact" in captured.err


def test_file_written_by_someone_is_kept(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    output = tmp_path / "models.py"
    output.write_text("precious = 1\n", encoding="utf-8")
    assert cli.main(["models", "-o", str(output)]) == 1
    assert output.read_text(encoding="utf-8") == "precious = 1\n"
    assert "was not written by this command" in capsys.readouterr().err


def test_mistakes(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["models", "my car=2-1"]) == 1
    assert "Car=2-1234567" in capsys.readouterr().err
    monkeypatch.delenv("HUBSPOT_TOKEN")
    assert cli.main(["models"]) == 1
    assert "HUBSPOT_TOKEN" in capsys.readouterr().err


def test_api_errors_are_shown_without_a_traceback(hubspot: FakeHubSpot, capsys: pytest.CaptureFixture[str]) -> None:
    hubspot.script(reply(401, {"message": "expired token"}))
    assert cli.main(["models", "contacts"]) == 1
    assert capsys.readouterr().err.startswith("hubwise: expired token")


def test_module_entry_point(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy

    monkeypatch.setattr(sys, "argv", ["hubwise", "models", "--help"])
    with pytest.raises(SystemExit) as caught:
        runpy.run_module("hubwise", run_name="__main__")
    assert caught.value.code == 0
