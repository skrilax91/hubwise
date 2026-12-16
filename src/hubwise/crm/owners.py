"""Users and teams that records can be assigned to."""

from collections.abc import AsyncIterator, Iterator

from hubwise._core.operation import Operation, Request, decoder, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Page
from hubwise.models.schema import Owner

__all__ = ["AsyncOwners", "Owners"]

_PAGE_SIZE = 100

_decode_owner = decoder(Owner)
_decode_page = decoder(Page[Owner])


class OwnerOperations:
    """Builds owner operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/crm/owners/{api_version}"

    def list_page(self, email: str | None, archived: bool, after: str | None) -> Operation[Page[Owner]]:
        params = {"limit": str(_PAGE_SIZE), "archived": str(archived).lower()}
        if email is not None:
            params["email"] = email
        if after is not None:
            params["after"] = after
        return Operation(Request(method="GET", path=self._path, params=params), _decode_page)

    def get(self, id: str, archived: bool) -> Operation[Owner]:
        params = {"archived": str(archived).lower()}
        return Operation(Request(method="GET", path=f"{self._path}/{segment(id)}", params=params), _decode_owner)


class Owners:
    """Owners of the account, read-only. Get it from :attr:`hubwise.Client.owners`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = OwnerOperations(api_version)

    def list(self, *, email: str | None = None, archived: bool = False) -> Iterator[Owner]:
        """Iterate over the active owners, or over the archived ones. ``email`` finds one person."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.list_page(email, archived, after))
            yield from page.results
            after = page.after
            if after is None:
                return

    def get(self, id: str, *, archived: bool = False) -> Owner:
        """Fetch an owner by ID. Set ``archived`` to find a deactivated one."""
        return self._transport.execute(self._ops.get(id, archived))


class AsyncOwners:
    """Owners of the account, read-only. Get it from :attr:`hubwise.AsyncClient.owners`."""

    def __init__(self, transport: AsyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = OwnerOperations(api_version)

    async def list(self, *, email: str | None = None, archived: bool = False) -> AsyncIterator[Owner]:
        """Iterate over the active owners, or over the archived ones. ``email`` finds one person."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.list_page(email, archived, after))
            for owner in page.results:
                yield owner
            after = page.after
            if after is None:
                return

    async def get(self, id: str, *, archived: bool = False) -> Owner:
        """Fetch an owner by ID. Set ``archived`` to find a deactivated one."""
        return await self._transport.execute(self._ops.get(id, archived))
