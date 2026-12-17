"""Compare hubwise with hubspot-api-client against a local fake of HubSpot.

Run from the root of the repository:

    uv run --with hubspot-api-client python benchmarks/compare.py

The fake server runs in another process, so that the client time is not mixed with the server's.
No request reaches HubSpot.
"""

import asyncio
import json
import multiprocessing
import socket
import statistics
import time
import tracemalloc
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from hubspot import HubSpot
from hubspot.crm.contacts import BatchInputSimplePublicObjectBatchInput, BatchReadInputSimplePublicObjectId

from hubwise import AsyncClient, Client, Contact, InMemoryRateLimiter, Prop, RateLimits

RECORDS = 10_000
PAGE = 100
RUNS = 5
PROPERTIES = ["email", "firstname", "lastname", "phone", "lifecyclestage", "hubspot_owner_id", "score", "last_visit"]


class Lead(Contact):
    score: Prop[int]
    last_visit: Prop[datetime]


# The fake server.


def record(id: int) -> dict[str, Any]:
    return {
        "id": str(id),
        "properties": {
            "email": f"person{id}@example.com",
            "firstname": "Jane",
            "lastname": "Doe",
            "phone": "+33 1 23 45 67 89",
            "lifecyclestage": "lead",
            "hubspot_owner_id": "123",
            "score": str(id % 100),
            "last_visit": "2026-12-01T10:00:00Z",
            "hs_object_id": str(id),
        },
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": "2026-12-01T00:00:00Z",
        "archived": False,
    }


def answer(method: str, target: str, body: bytes) -> bytes:
    url = urlsplit(target)
    if method == "GET":
        start = int(parse_qs(url.query).get("after", ["1"])[0])
        page: dict[str, Any] = {"results": [record(id) for id in range(start, min(start + PAGE, RECORDS + 1))]}
        if start + PAGE <= RECORDS:
            page["paging"] = {"next": {"after": str(start + PAGE)}}
        return json.dumps(page).encode()
    inputs = json.loads(body)["inputs"]
    results = [record(int(item["id"])) for item in inputs]
    now = "2026-12-17T00:00:00Z"
    return json.dumps({"status": "COMPLETE", "results": results, "startedAt": now, "completedAt": now}).encode()


async def serve(port: int, latency: float) -> None:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while head := await reader.readuntil(b"\r\n\r\n"):
            lines = head.decode().split("\r\n")
            method, target, _ = lines[0].split(" ")
            headers = dict(line.lower().split(": ", 1) for line in lines[1:] if ": " in line)
            body = await reader.readexactly(int(headers.get("content-length", 0)))
            content = answer(method, target, body)
            if latency:
                await asyncio.sleep(latency)
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(content)}\r\n\r\n".encode()
                + content
            )
            await writer.drain()

    async def guarded(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await handle(reader, writer)
        except asyncio.IncompleteReadError, ConnectionError:
            writer.close()

    server = await asyncio.start_server(guarded, "127.0.0.1", port, backlog=256)
    async with server:
        await server.serve_forever()


def run_server(port: int, latency: float) -> None:
    asyncio.run(serve(port, latency))


def start_server(latency: float) -> tuple[multiprocessing.Process, str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = multiprocessing.Process(target=run_server, args=(port, latency), daemon=True)
    process.start()
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port)).close()
            break
        except OSError:
            time.sleep(0.05)
    return process, f"http://127.0.0.1:{port}"


# The scenarios. Each one returns what it read or wrote, so that both libraries do the same work.

IDS = [str(id) for id in range(1, RECORDS + 1)]


def chunks(items: list[Any]) -> list[list[Any]]:
    return [items[i : i + PAGE] for i in range(0, len(items), PAGE)]


def official(url: str) -> HubSpot:
    return HubSpot(access_token="token", host=url)


def hubwise(url: str) -> Client:
    # HubSpot's quotas would make every scenario wait. The fake server has none.
    return Client("token", base_url=url, rate_limiter=InMemoryRateLimiter(RateLimits(default=1_000_000)))


def official_list(hs: HubSpot) -> list[Any]:
    found, after = [], None
    while True:
        page = hs.crm.contacts.basic_api.get_page(limit=PAGE, after=after, properties=PROPERTIES)
        found += page.results
        if page.paging is None or page.paging.next is None:
            return found
        after = page.paging.next.after


def official_get_many(hs: HubSpot) -> list[Any]:
    found = []
    for group in chunks(IDS):
        body = BatchReadInputSimplePublicObjectId(inputs=[{"id": id} for id in group], properties=PROPERTIES)
        found += hs.crm.contacts.batch_api.read(body).results
    return found


def official_update_many(hs: HubSpot) -> list[Any]:
    saved = []
    for group in chunks(IDS):
        body = BatchInputSimplePublicObjectBatchInput(
            inputs=[{"id": id, "properties": {"firstname": "Ann"}} for id in group]
        )
        saved += hs.crm.contacts.batch_api.update(body).results
    return saved


def hubwise_list(hs: Client) -> list[Lead]:
    return list(hs.objects(Lead).list())


def hubwise_get_many(hs: Client) -> list[Lead]:
    return hs.objects(Lead).get_many(IDS).succeeded


def hubwise_update_many(hs: Client) -> list[Lead]:
    leads = [Lead(id=id) for id in IDS]
    for lead in leads:
        lead.firstname = "Ann"
    return hs.objects(Lead).update_many(leads).succeeded


async def async_list(hs: AsyncClient) -> list[Lead]:
    return [lead async for lead in hs.objects(Lead).list()]


async def async_get_many(hs: AsyncClient) -> list[Lead]:
    return (await hs.objects(Lead).get_many(IDS)).succeeded


async def async_update_many(hs: AsyncClient) -> list[Lead]:
    leads = [Lead(id=id) for id in IDS]
    for lead in leads:
        lead.firstname = "Ann"
    return (await hs.objects(Lead).update_many(leads)).succeeded


SCENARIOS = {
    "list 10,000 contacts": (official_list, hubwise_list, async_list),
    "get_many 10,000 contacts": (official_get_many, hubwise_get_many, async_get_many),
    "update_many 10,000 contacts": (official_update_many, hubwise_update_many, async_update_many),
}


# Each scenario reads two properties of every record: hubwise converts the values when they are read.


def use_official(records: list[Any]) -> list[Any]:
    assert sum(int(item.properties["score"]) for item in records) > 0
    assert all(item.properties["email"] for item in records)
    return records


def use_hubwise(leads: list[Lead]) -> list[Lead]:
    assert sum(lead.score or 0 for lead in leads) > 0
    assert all(lead.email for lead in leads)
    return leads


# Measures.


def measure(run: Callable[[], list[Any]], runs: int) -> tuple[float, float]:
    """Median wall time and client CPU time, in seconds."""
    walls, cpus = [], []
    for _ in range(runs):
        wall, cpu = time.perf_counter(), time.process_time()
        assert len(run()) == RECORDS
        walls.append(time.perf_counter() - wall)
        cpus.append(time.process_time() - cpu)
    return statistics.median(walls), statistics.median(cpus)


def peak_memory(run: Callable[[], list[Any]]) -> float:
    """Memory allocated while the results are held, in MB."""
    tracemalloc.start()
    results = run()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    del results
    return peak / 1_000_000


def run_async(scenario: Callable[[AsyncClient], Any], url: str) -> list[Any]:
    async def main() -> list[Any]:
        limiter = InMemoryRateLimiter(RateLimits(default=1_000_000))
        async with AsyncClient("token", base_url=url, rate_limiter=limiter) as hs:
            return await scenario(hs)  # type: ignore[no-any-return]

    return asyncio.run(main())


def compare(latency: float, memory: bool) -> None:
    process, url = start_server(latency)
    print(f"\n### Server answering in {latency * 1000:.0f} ms\n")
    print("| Scenario | Library | Time | Client CPU |" + (" Memory |" if memory else ""))
    print("| --- | --- | ---: | ---: |" + (" ---: |" if memory else ""))
    try:
        hs, client = official(url), hubwise(url)
        for name, (theirs, ours, ours_async) in SCENARIOS.items():
            runs = {
                "hubspot-api-client": lambda theirs=theirs: use_official(theirs(hs)),
                "hubwise": lambda ours=ours: use_hubwise(ours(client)),
                "hubwise async": lambda ours_async=ours_async: use_hubwise(run_async(ours_async, url)),
            }
            for library, run in runs.items():
                wall, cpu = measure(run, RUNS if memory else 3)
                row = f"| {name} | {library} | {wall:.2f} s | {cpu:.2f} s |"
                if memory:
                    row += f" {peak_memory(run):.0f} MB |"
                print(row, flush=True)
        client.close()
    finally:
        process.terminate()


if __name__ == "__main__":
    compare(0.0, memory=True)
    compare(0.05, memory=False)
