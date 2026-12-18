from typing import Any

import pytest

from hubwise import AsyncClient, Client, ConflictError, NotFoundError

from .conftest import FakeHubSpot, reply

USER: dict[str, Any] = {
    "id": "7",
    "email": "jane@b.c",
    "firstName": "Jane",
    "lastName": "Doe",
    "roleIds": ["3"],
    "primaryTeamId": "11",
    "secondaryTeamIds": ["12"],
    "seatNames": ["view-only"],
    "superAdmin": False,
}
TEAM: dict[str, Any] = {"id": "11", "name": "Sales", "userIds": ["7"], "secondaryUserIds": ["8"]}
ROLE: dict[str, Any] = {"id": "3", "name": "Sales rep", "requiresBillingWrite": False}


def test_list_follows_pages(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [USER], "paging": {"next": {"after": "Q0%3D"}}}),
        reply(json={"results": [{"id": "8", "email": "joe@b.c"}]}),
    )
    jane, joe = client.users.list()
    assert (jane.role_ids, jane.primary_team_id, jane.secondary_team_ids) == (("3",), "11", ("12",))
    assert (jane.seat_names, jane.super_admin, joe.first_name) == (("view-only",), False, None)
    assert hubspot.path(0) == "/settings/users/2026-09/"
    assert dict(hubspot.requests[1].url.params) == {"limit": "100", "after": "Q0%3D"}


def test_get(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=USER), reply(json=USER), reply(404))
    assert client.users.get("7").email == "jane@b.c"
    assert hubspot.path() == "/settings/users/2026-09/7"
    client.users.get_by_email("Jane@b.c")
    assert hubspot.path() == "/settings/users/2026-09/Jane%40b.c"
    assert hubspot.requests[-1].url.params["idProperty"] == "EMAIL"
    with pytest.raises(NotFoundError):
        client.users.get("1")


def test_create(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(201, {"id": "7", "email": "jane@b.c"}), reply(201, USER), reply(409, {"message": "exists"}))
    assert client.users.create("jane@b.c").id == "7"
    assert hubspot.body() == {"email": "jane@b.c", "sendWelcomeEmail": False}
    client.users.create(
        "jane@b.c",
        send_welcome_email=True,
        first_name="Jane",
        role_id="3",
        primary_team_id="11",
        secondary_team_ids=(team for team in ["12"]),
    )
    assert hubspot.body() == {
        "email": "jane@b.c",
        "sendWelcomeEmail": True,
        "firstName": "Jane",
        "roleId": "3",
        "primaryTeamId": "11",
        "secondaryTeamIds": ["12"],
    }
    with pytest.raises(ConflictError):
        client.users.create("jane@b.c")
    assert len(hubspot.requests) == 3


def test_update_sends_only_the_changes(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"id": "7", "email": "jane@b.c"}), reply(json={"id": "7", "email": "jane@b.c"}))
    client.users.update("7", role_id="3", last_name="Doe")
    assert hubspot.requests[-1].method == "PUT"
    assert hubspot.body() == {"roleId": "3", "lastName": "Doe"}
    client.users.update("7", role_id=None)
    assert hubspot.body() == {"roleId": None}
    with pytest.raises(TypeError, match="nothing to update"):
        client.users.update("7")
    with pytest.raises(ValueError, match="cannot be taken away"):
        client.users.update("7", secondary_team_ids=[])
    assert len(hubspot.requests) == 2


def test_delete(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(204))
    client.users.delete("7")
    assert (hubspot.requests[-1].method, hubspot.path()) == ("DELETE", "/settings/users/2026-09/7")


def test_roles_and_teams(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [ROLE]}), reply(json={"results": [TEAM]}))
    [role] = client.users.roles()
    assert (role.id, role.name, hubspot.path()) == ("3", "Sales rep", "/settings/users/2026-09/roles")
    [team] = client.users.teams()
    assert (team.name, team.user_ids, team.secondary_user_ids) == ("Sales", ("7",), ("8",))
    assert hubspot.path() == "/settings/users/2026-09/teams"


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [USER]}),
        reply(json=USER),
        reply(json=USER),
        reply(201, USER),
        reply(json=USER),
        reply(204),
        reply(json={"results": [ROLE]}),
        reply(json={"results": [TEAM]}),
    )
    users = aclient.users
    assert [user.id async for user in users.list()] == ["7"]
    assert (await users.get("7")).id == (await users.get_by_email("jane@b.c")).id
    await users.create("jane@b.c", first_name="Jane")
    await users.update("7", first_name="Jane")
    await users.delete("7")
    assert [role.id for role in await users.roles()] == ["3"]
    assert [team.id for team in await users.teams()] == ["11"]
