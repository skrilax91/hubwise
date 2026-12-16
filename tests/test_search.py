from datetime import UTC, datetime

import pytest

from hubwise import AsyncClient, Client, Contact, CrmObject, Prop, SearchLimitError

from .conftest import FakeHubSpot, record, reply


class Lead(CrmObject, object_type="contacts"):
    email: Prop[str]
    score: Prop[int] = Prop("hs_lead_score")
    seen: Prop[datetime]


def test_filters_become_an_or_of_ands() -> None:
    where = (Lead.score > 50) & ((Lead.email == "a@b.c") | Lead.email.is_unknown())
    assert where.to_wire() == [
        {
            "filters": [
                {"propertyName": "hs_lead_score", "operator": "GT", "value": "50"},
                {"propertyName": "email", "operator": "EQ", "value": "a@b.c"},
            ]
        },
        {
            "filters": [
                {"propertyName": "hs_lead_score", "operator": "GT", "value": "50"},
                {"propertyName": "email", "operator": "NOT_HAS_PROPERTY"},
            ]
        },
    ]


def test_every_operator() -> None:
    conditions = [
        Lead.score != 1,
        Lead.score < 1,
        Lead.score <= 1,
        Lead.score >= 1,
        Lead.score.between(1, 2),
        Lead.score.in_([1, 2]),
        Lead.score.not_in([1]),
        Lead.email.is_known(),
        Lead.email.contains("*@b.c"),
        Lead.email.not_contains("x"),
    ]
    wire = [condition.to_wire()[0]["filters"][0] for condition in conditions]
    assert [item["operator"] for item in wire] == [
        "NEQ", "LT", "LTE", "GTE", "BETWEEN", "IN", "NOT_IN", "HAS_PROPERTY", "CONTAINS_TOKEN", "NOT_CONTAINS_TOKEN",
    ]  # fmt: skip
    assert (wire[4]["value"], wire[4]["highValue"]) == ("1", "2")
    assert wire[5]["values"] == ["1", "2"]


def test_datetimes_are_searched_as_timestamps() -> None:
    where = Lead.seen > datetime(2026, 3, 1, 12, tzinfo=UTC)
    assert where.to_wire()[0]["filters"][0]["value"] == "1772366400000"


def test_misuse_is_rejected(client: Client) -> None:
    with pytest.raises(TypeError, match="truth value"):
        bool((Lead.score > 1) and (Lead.score < 3))
    with pytest.raises(TypeError, match="is_known"):
        _ = Lead.score == None  # noqa: E711
    with pytest.raises(ValueError, match="at least one"):
        Lead.score.in_([])
    with pytest.raises(ValueError, match="at most"):
        client.objects(Lead).search(*[Lead.score > 1] * 7)


def test_pages_continue_after_the_last_id(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [record("1"), record("2")], "paging": {"next": {"after": "2"}}}),
        reply(json={"results": [record("3")]}),
    )
    found = [lead.id for lead in client.objects(Lead).search(Lead.score > 50)]
    assert found == ["1", "2", "3"]
    assert hubspot.path() == "/crm/objects/2026-09/contacts/search"
    assert hubspot.body(0)["sorts"] == [{"propertyName": "hs_object_id", "direction": "ASCENDING"}]
    assert hubspot.body(0)["properties"] == ["email", "hs_lead_score", "seen"]
    assert hubspot.body(1)["filterGroups"][0]["filters"][1] == {
        "propertyName": "hs_object_id",
        "operator": "GT",
        "value": "2",
    }
    assert "after" not in hubspot.body(1)


def test_custom_sort_uses_offsets_and_stops_at_the_cap(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [record("1")], "paging": {"next": {"after": "200"}}}),
        reply(json={"results": [record("2")], "paging": {"next": {"after": "10000"}}}),
    )
    results = client.objects(Lead).search(sort=Lead.score.desc(), query="jane")
    assert [next(results).id, next(results).id] == ["1", "2"]
    with pytest.raises(SearchLimitError):
        next(results)
    assert hubspot.body(1)["after"] == "200"
    assert hubspot.body(1)["query"] == "jane"


def test_full_filter_falls_back_to_offsets(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": []}))
    assert list(client.objects(Lead).search(*[Lead.score > 1] * 6)) == []
    assert hubspot.body()["sorts"] == []


def test_limit_and_count(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [record("1")], "paging": {"next": {"after": "1"}}}),
        reply(json={"results": [record("1")], "total": 12345}),
    )
    assert len(list(client.objects(Lead).search(limit=1))) == 1
    assert hubspot.body()["limit"] == 1
    assert client.objects(Lead).count(Lead.score > 1) == 12345
    assert list(client.objects(Lead).search(limit=0)) == []
    with pytest.raises(ValueError, match="positive"):
        list(client.objects(Lead).search(limit=-1))


async def test_async_search(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [record("1")], "paging": {"next": {"after": "1"}}}),
        reply(json={"results": [record("2")]}),
        reply(json={"results": [], "total": 2}),
    )
    assert [lead.id async for lead in aclient.objects(Contact).search()] == ["1", "2"]
    assert await aclient.objects(Contact).count() == 2
