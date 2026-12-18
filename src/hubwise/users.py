"""People who can log in to the account, their roles and their teams."""

from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from typing import Any, TypedDict, Unpack

import msgspec

from hubwise._core.operation import Operation, Request, decoder, discard, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Page
from hubwise.models.schema import Team

__all__ = ["AsyncUsers", "Role", "User", "UserDetails", "Users"]

_PAGE_SIZE = 100


class User(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """Someone who can log in to the account. To assign records to them, use their owner: see ``hs.owners``."""

    id: str
    email: str
    first_name: str | None = None
    last_name: str | None = None
    role_ids: tuple[str, ...] = ()
    primary_team_id: str | None = None
    secondary_team_ids: tuple[str, ...] = ()
    seat_names: tuple[str, ...] = ()
    super_admin: bool = False


class Role(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A set of permissions, made in the settings of the account."""

    id: str
    name: str
    requires_billing_write: bool = False


class UserDetails(TypedDict, total=False):
    """What can be set on a user. ``role_id`` and the teams must already exist in the account.

    ``role_id=None`` removes the role. A team cannot be taken away: HubSpot ignores it.
    """

    first_name: str
    last_name: str
    role_id: str | None
    primary_team_id: str
    secondary_team_ids: Iterable[str]


_decode_user = decoder(User)
_decode_users = decoder(Page[User])
_decode_roles = decoder(Page[Role])
_decode_teams = decoder(Page[Team])


_KEYS = {
    "first_name": "firstName",
    "last_name": "lastName",
    # HubSpot reads ``roleId``: a ``roleIds`` list is accepted, then silently ignored.
    "role_id": "roleId",
    "primary_team_id": "primaryTeamId",
    "secondary_team_ids": "secondaryTeamIds",
}


def _to_wire(details: UserDetails) -> dict[str, Any]:
    body: dict[str, Any] = {_KEYS[name]: value for name, value in details.items()}
    if "secondary_team_ids" in details:
        body["secondaryTeamIds"] = list(details["secondary_team_ids"])
        if not body["secondaryTeamIds"]:
            raise ValueError("HubSpot ignores an empty list of secondary teams: teams cannot be taken away")
    return body


class UserOperations:
    """Builds user operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/settings/users/{api_version}"

    def list_page(self, after: str | None) -> Operation[Page[User]]:
        params = {"limit": str(_PAGE_SIZE)}
        if after is not None:
            params["after"] = after
        return Operation(Request(method="GET", path=f"{self._path}/", params=params), _decode_users)

    def get(self, id: str) -> Operation[User]:
        return Operation(Request(method="GET", path=f"{self._path}/{segment(id)}"), _decode_user)

    def get_by_email(self, email: str) -> Operation[User]:
        path = f"{self._path}/{segment(email)}"
        return Operation(Request(method="GET", path=path, params={"idProperty": "EMAIL"}), _decode_user)

    def create(self, email: str, send_welcome_email: bool, details: UserDetails) -> Operation[User]:
        body = {"email": email, "sendWelcomeEmail": send_welcome_email, **_to_wire(details)}
        return Operation(Request(method="POST", path=f"{self._path}/", json=body), _decode_user)

    def update(self, id: str, details: UserDetails) -> Operation[None]:
        if not details:
            raise TypeError("nothing to update: pass at least one change")
        return Operation(Request(method="PUT", path=f"{self._path}/{segment(id)}", json=_to_wire(details)), discard)

    def delete(self, id: str) -> Operation[None]:
        return Operation(Request(method="DELETE", path=f"{self._path}/{segment(id)}"), discard)

    def roles(self) -> Operation[Page[Role]]:
        return Operation(Request(method="GET", path=f"{self._path}/roles"), _decode_roles)

    def teams(self) -> Operation[Page[Team]]:
        return Operation(Request(method="GET", path=f"{self._path}/teams"), _decode_teams)


class Users:
    """Users of the account, their roles and their teams. Get it from :attr:`hubwise.Client.users`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = UserOperations(api_version)

    def list(self) -> Iterator[User]:
        """Iterate over the users of the account."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.list_page(after))
            yield from page.results
            after = page.after
            if after is None:
                return

    def get(self, id: str) -> User:
        """Fetch a user by ID."""
        return self._transport.execute(self._ops.get(id))

    def get_by_email(self, email: str) -> User:
        """Fetch a user by email address, whatever its case."""
        return self._transport.execute(self._ops.get_by_email(email))

    def create(self, email: str, *, send_welcome_email: bool = False, **details: Unpack[UserDetails]) -> User:
        """Invite someone to the account. Raises :class:`hubwise.ConflictError` if they are already a user."""
        return self._transport.execute(self._ops.create(email, send_welcome_email, details))

    def update(self, id: str, **details: Unpack[UserDetails]) -> None:
        """Change a user. HubSpot refuses to rename someone who has not accepted their invitation yet."""
        self._transport.execute(self._ops.update(id, details))

    def delete(self, id: str) -> None:
        """Remove a user from the account. Removing one that is already gone does nothing."""
        self._transport.execute(self._ops.delete(id))

    def roles(self) -> Sequence[Role]:
        """The roles that can be given to users."""
        return self._transport.execute(self._ops.roles()).results

    def teams(self) -> Sequence[Team]:
        """The teams of the account, with their members. Teams are made in the settings of the account."""
        return self._transport.execute(self._ops.teams()).results


class AsyncUsers:
    """Users of the account, their roles and their teams. Get it from :attr:`hubwise.AsyncClient.users`."""

    def __init__(self, transport: AsyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = UserOperations(api_version)

    async def list(self) -> AsyncIterator[User]:
        """Iterate over the users of the account."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.list_page(after))
            for user in page.results:
                yield user
            after = page.after
            if after is None:
                return

    async def get(self, id: str) -> User:
        """Fetch a user by ID."""
        return await self._transport.execute(self._ops.get(id))

    async def get_by_email(self, email: str) -> User:
        """Fetch a user by email address, whatever its case."""
        return await self._transport.execute(self._ops.get_by_email(email))

    async def create(self, email: str, *, send_welcome_email: bool = False, **details: Unpack[UserDetails]) -> User:
        """Invite someone to the account. Raises :class:`hubwise.ConflictError` if they are already a user."""
        return await self._transport.execute(self._ops.create(email, send_welcome_email, details))

    async def update(self, id: str, **details: Unpack[UserDetails]) -> None:
        """Change a user. HubSpot refuses to rename someone who has not accepted their invitation yet."""
        await self._transport.execute(self._ops.update(id, details))

    async def delete(self, id: str) -> None:
        """Remove a user from the account. Removing one that is already gone does nothing."""
        await self._transport.execute(self._ops.delete(id))

    async def roles(self) -> Sequence[Role]:
        """The roles that can be given to users."""
        return (await self._transport.execute(self._ops.roles())).results

    async def teams(self) -> Sequence[Team]:
        """The teams of the account, with their members. Teams are made in the settings of the account."""
        return (await self._transport.execute(self._ops.teams())).results
