"""Files stored in HubSpot, and their folders."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict, Unpack

import msgspec

from hubwise._core.operation import FileSource, Operation, Request, decoder, discard, segment, upload
from hubwise._core.polling import apoll, poll
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Page, SignedUrl, TaskLocator, Wire
from hubwise.errors import HubwiseError

__all__ = ["AsyncFiles", "File", "Files", "Folder"]

type Access = Literal["PRIVATE", "PUBLIC_INDEXABLE", "PUBLIC_NOT_INDEXABLE"]

_PAGE_SIZE = 100


class File(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A file stored in HubSpot. ``url`` only opens public files: see :meth:`Files.signed_url`."""

    id: str
    name: str | None = None
    path: str | None = None
    extension: str | None = None
    type: str | None = None
    size: int | None = None
    access: str | None = None
    url: str | None = None
    parent_folder_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    expires_ms: int | None = msgspec.field(default=None, name="expiresAt")

    @property
    def expires_at(self) -> datetime | None:
        """When HubSpot will delete the file."""
        return None if self.expires_ms is None else datetime.fromtimestamp(self.expires_ms / 1000, UTC)


class Folder(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A folder of files."""

    id: str
    name: str
    path: str | None = None
    parent_folder_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class UploadOptions(TypedDict, total=False):
    """Where to store a file, and who can see it. Give ``folder_path`` or ``folder_id``."""

    folder_path: str
    folder_id: str
    name: str
    access: Access
    overwrite: bool
    expires_in_days: int


class FileChanges(TypedDict, total=False):
    """What can be changed on a file without sending it again."""

    name: str
    access: Access
    parent_folder_id: str


class FolderChanges(TypedDict, total=False):
    """What can be changed on a folder."""

    name: str
    parent_folder_id: str


class _UploadError(Wire):
    message: str = "unknown error"


class _UploadTask(Wire):
    status: str
    result: File | None = None
    errors: tuple[_UploadError, ...] = ()

    @property
    def finished(self) -> bool:
        return self.status in {"COMPLETE", "CANCELED"}

    def file(self) -> File:
        if self.result is None:
            reason = self.errors[0].message if self.errors else self.status
            raise HubwiseError(f"HubSpot could not import the file: {reason}")
        return self.result


_decode_file = decoder(File)
_decode_files = decoder(Page[File])
_decode_folder = decoder(Folder)
_decode_folders = decoder(Page[Folder])
_decode_signed_url = decoder(SignedUrl)
_decode_locator = decoder(TaskLocator)
_decode_task = decoder(_UploadTask)


class FileOperations:
    """Builds file operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._files = f"/files/{api_version}/files"
        self._folders = f"/files/{api_version}/folders"

    def upload(self, source: FileSource, options: UploadOptions) -> Operation[File]:
        _check_folder(options)
        settings: dict[str, Any] = {
            "access": options.get("access", "PRIVATE"),
            "overwrite": options.get("overwrite", False),
        }
        if "expires_in_days" in options:
            settings["ttl"] = _duration(options["expires_in_days"])
        form = {"options": msgspec.json.encode(settings).decode()}
        for key, field in (("folder_path", "folderPath"), ("folder_id", "folderId"), ("name", "fileName")):
            if key in options:
                form[field] = str(options[key])  # type: ignore[literal-required]
        file = upload("file", source, options.get("name"))
        return Operation(Request(method="POST", path=self._files, form=form, files=[file]), _decode_file)

    def import_from_url(self, url: str, options: UploadOptions) -> Operation[str]:
        _check_folder(options)
        body: dict[str, Any] = {
            "url": url,
            "access": options.get("access", "PRIVATE"),
            "overwrite": options.get("overwrite", False),
        }
        if "expires_in_days" in options:
            body["ttl"] = _duration(options["expires_in_days"])
        for key, field in (("folder_path", "folderPath"), ("folder_id", "folderId"), ("name", "name")):
            if key in options:
                body[field] = options[key]  # type: ignore[literal-required]
        request = Request(method="POST", path=f"{self._files}/import-from-url/async", json=body)
        return Operation(request, lambda content: _decode_locator(content).id)

    def import_status(self, task: str) -> Operation[_UploadTask]:
        path = f"{self._files}/import-from-url/async/tasks/{segment(task)}/status"
        return Operation(Request(method="GET", path=path), _decode_task)

    def list_page(
        self, folder_id: str | None, name: str | None, path: str | None, extension: str | None, after: str | None
    ) -> Operation[Page[File]]:
        params = _params(parentFolderIds=folder_id, name=name, path=path, extension=extension, after=after)
        return Operation(Request(method="GET", path=f"{self._files}/search", params=params), _decode_files)

    def get(self, id: str) -> Operation[File]:
        return Operation(Request(method="GET", path=self._file(id)), _decode_file)

    def update(self, id: str, changes: FileChanges) -> Operation[File]:
        return Operation(Request(method="PATCH", path=self._file(id), json=_changes(changes)), _decode_file)

    def replace(self, id: str, source: FileSource) -> Operation[File]:
        # HubSpot refuses another extension, but accepts a name that has none.
        file = upload("file", source, "file" if isinstance(source, bytes) else None)
        return Operation(Request(method="PUT", path=self._file(id), form={"options": "{}"}, files=[file]), _decode_file)

    def delete(self, id: str) -> Operation[None]:
        return Operation(Request(method="DELETE", path=self._file(id)), discard)

    def purge(self, id: str) -> Operation[None]:
        return Operation(Request(method="DELETE", path=f"{self._file(id)}/gdpr-delete"), discard)

    def download(self, id: str) -> Operation[bytes]:
        return Operation(Request(method="GET", path=f"{self._file(id)}/download"), bytes)

    def signed_url(self, id: str, expires_in: int | None) -> Operation[str]:
        params = {} if expires_in is None else {"expirationSeconds": str(expires_in)}
        request = Request(method="GET", path=f"{self._file(id)}/signed-url", params=params)
        return Operation(request, lambda content: _decode_signed_url(content).url)

    def folders_page(self, parent_id: str | None, name: str | None, after: str | None) -> Operation[Page[Folder]]:
        params = _params(parentFolderIds=parent_id, name=name, after=after)
        return Operation(Request(method="GET", path=f"{self._folders}/search", params=params), _decode_folders)

    def get_folder(self, id_or_path: str) -> Operation[Folder]:
        return Operation(Request(method="GET", path=self._folder(id_or_path.strip("/"))), _decode_folder)

    def create_folder(self, name: str, parent_id: str | None) -> Operation[Folder]:
        # A parent can also be given by its path, but HubSpot ignores a path that does not exist.
        body = {"name": name} if parent_id is None else {"name": name, "parentFolderId": parent_id}
        return Operation(Request(method="POST", path=self._folders, json=body), _decode_folder)

    def update_folder(self, id: str, changes: FolderChanges) -> Operation[Folder]:
        return Operation(Request(method="PATCH", path=self._folder(id), json=_changes(changes)), _decode_folder)

    def delete_folder(self, id: str) -> Operation[None]:
        return Operation(Request(method="DELETE", path=self._folder(id)), discard)

    def _file(self, id: str) -> str:
        return f"{self._files}/{segment(id)}"

    def _folder(self, id: str) -> str:
        return f"{self._folders}/{segment(id)}"


def _check_folder(options: UploadOptions) -> None:
    if ("folder_path" in options) == ("folder_id" in options):
        raise TypeError("pass either folder_path or folder_id")


def _duration(days: int) -> str:
    if not 1 <= days <= 365:
        raise ValueError("expires_in_days must be between 1 and 365")
    return f"P{days}D"


def _params(**values: str | None) -> dict[str, str]:
    return {"limit": str(_PAGE_SIZE)} | {name: value for name, value in values.items() if value is not None}


def _changes(changes: FileChanges | FolderChanges) -> dict[str, Any]:
    if not changes:
        raise TypeError("nothing to update: pass at least one change")
    names = {"parent_folder_id": "parentFolderId"}
    return {names.get(name, name): value for name, value in changes.items()}


class Files:
    """Files of the account. Get it from :attr:`hubwise.Client.files`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = FileOperations(api_version)

    def upload(self, source: FileSource, **options: Unpack[UploadOptions]) -> File:
        """Send a file, given by its path or as ``bytes`` with a ``name``. It is private by default.

        A folder that does not exist is created. If the name is taken, HubSpot picks another one unless
        ``overwrite`` is set.
        """
        return self._transport.execute(self._ops.upload(source, options))

    def upload_from_url(self, url: str, *, timeout: float | None = 300, **options: Unpack[UploadOptions]) -> File:
        """Let HubSpot fetch a file from a public address, and wait for it."""
        task = self._transport.execute(self._ops.import_from_url(url, options))
        status = self._ops.import_status(task)
        return poll(lambda: self._transport.execute(status), lambda state: state.finished, None, timeout).file()

    def list(
        self,
        *,
        folder_id: str | None = None,
        name: str | None = None,
        path: str | None = None,
        extension: str | None = None,
    ) -> Iterator[File]:
        """Iterate over the files that match every given criterion. ``folder_id`` excludes the subfolders."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.list_page(folder_id, name, path, extension, after))
            yield from page.results
            after = page.after
            if after is None:
                return

    def get(self, id: str) -> File:
        """Fetch the details of a file, not its content."""
        return self._transport.execute(self._ops.get(id))

    def download(self, id: str) -> bytes:
        """Fetch the content of a file, public or private."""
        return self._transport.execute(self._ops.download(id))

    def signed_url(self, id: str, *, expires_in: int | None = None) -> str:
        """Create a temporary address that opens a file without a token, even a private one.

        ``expires_in`` is in seconds.
        """
        return self._transport.execute(self._ops.signed_url(id, expires_in))

    def update(self, id: str, **changes: Unpack[FileChanges]) -> File:
        """Rename a file, move it, or change who can see it."""
        return self._transport.execute(self._ops.update(id, changes))

    def replace(self, id: str, source: FileSource) -> File:
        """Send a new content for a file. It keeps its ID, name, address and access.

        The extension must be the same. If the file was going to expire, it does not any more.
        """
        return self._transport.execute(self._ops.replace(id, source))

    def delete(self, id: str) -> None:
        """Delete a file. HubSpot keeps its content, out of reach: see :meth:`purge`."""
        self._transport.execute(self._ops.delete(id))

    def purge(self, id: str) -> None:
        """Delete a file and its content for good, as the GDPR requires."""
        self._transport.execute(self._ops.purge(id))

    def list_folders(self, *, parent_id: str | None = None, name: str | None = None) -> Iterator[Folder]:
        """Iterate over the folders that match every given criterion."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.folders_page(parent_id, name, after))
            yield from page.results
            after = page.after
            if after is None:
                return

    def get_folder(self, id_or_path: str) -> Folder:
        """Fetch a folder by ID, or by path such as ``/contracts/2026``."""
        return self._transport.execute(self._ops.get_folder(id_or_path))

    def create_folder(self, name: str, *, parent_id: str | None = None) -> Folder:
        """Create a folder, at the root unless ``parent_id`` is given."""
        return self._transport.execute(self._ops.create_folder(name, parent_id))

    def update_folder(self, id: str, **changes: Unpack[FolderChanges]) -> Folder:
        """Rename or move a folder."""
        return self._transport.execute(self._ops.update_folder(id, changes))

    def delete_folder(self, id: str) -> None:
        """Delete a folder **and everything in it**."""
        self._transport.execute(self._ops.delete_folder(id))


class AsyncFiles:
    """Files of the account. Get it from :attr:`hubwise.AsyncClient.files`."""

    def __init__(self, transport: AsyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = FileOperations(api_version)

    async def upload(self, source: FileSource, **options: Unpack[UploadOptions]) -> File:
        """Send a file, given by its path or as ``bytes`` with a ``name``. It is private by default.

        A folder that does not exist is created. If the name is taken, HubSpot picks another one unless
        ``overwrite`` is set.
        """
        return await self._transport.execute(self._ops.upload(source, options))

    async def upload_from_url(self, url: str, *, timeout: float | None = 300, **options: Unpack[UploadOptions]) -> File:
        """Let HubSpot fetch a file from a public address, and wait for it."""
        task = await self._transport.execute(self._ops.import_from_url(url, options))
        status = self._ops.import_status(task)
        state = await apoll(lambda: self._transport.execute(status), lambda state: state.finished, None, timeout)
        return state.file()

    async def list(
        self,
        *,
        folder_id: str | None = None,
        name: str | None = None,
        path: str | None = None,
        extension: str | None = None,
    ) -> AsyncIterator[File]:
        """Iterate over the files that match every given criterion. ``folder_id`` excludes the subfolders."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.list_page(folder_id, name, path, extension, after))
            for item in page.results:
                yield item
            after = page.after
            if after is None:
                return

    async def get(self, id: str) -> File:
        """Fetch the details of a file, not its content."""
        return await self._transport.execute(self._ops.get(id))

    async def download(self, id: str) -> bytes:
        """Fetch the content of a file, public or private."""
        return await self._transport.execute(self._ops.download(id))

    async def signed_url(self, id: str, *, expires_in: int | None = None) -> str:
        """Create a temporary address that opens a file without a token, even a private one.

        ``expires_in`` is in seconds.
        """
        return await self._transport.execute(self._ops.signed_url(id, expires_in))

    async def update(self, id: str, **changes: Unpack[FileChanges]) -> File:
        """Rename a file, move it, or change who can see it."""
        return await self._transport.execute(self._ops.update(id, changes))

    async def replace(self, id: str, source: FileSource) -> File:
        """Send a new content for a file. It keeps its ID, name, address and access.

        The extension must be the same. If the file was going to expire, it does not any more.
        """
        return await self._transport.execute(self._ops.replace(id, source))

    async def delete(self, id: str) -> None:
        """Delete a file. HubSpot keeps its content, out of reach: see :meth:`purge`."""
        await self._transport.execute(self._ops.delete(id))

    async def purge(self, id: str) -> None:
        """Delete a file and its content for good, as the GDPR requires."""
        await self._transport.execute(self._ops.purge(id))

    async def list_folders(self, *, parent_id: str | None = None, name: str | None = None) -> AsyncIterator[Folder]:
        """Iterate over the folders that match every given criterion."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.folders_page(parent_id, name, after))
            for item in page.results:
                yield item
            after = page.after
            if after is None:
                return

    async def get_folder(self, id_or_path: str) -> Folder:
        """Fetch a folder by ID, or by path such as ``/contracts/2026``."""
        return await self._transport.execute(self._ops.get_folder(id_or_path))

    async def create_folder(self, name: str, *, parent_id: str | None = None) -> Folder:
        """Create a folder, at the root unless ``parent_id`` is given."""
        return await self._transport.execute(self._ops.create_folder(name, parent_id))

    async def update_folder(self, id: str, **changes: Unpack[FolderChanges]) -> Folder:
        """Rename or move a folder."""
        return await self._transport.execute(self._ops.update_folder(id, changes))

    async def delete_folder(self, id: str) -> None:
        """Delete a folder **and everything in it**."""
        await self._transport.execute(self._ops.delete_folder(id))
