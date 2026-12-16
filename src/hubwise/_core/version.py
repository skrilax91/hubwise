"""Where HubSpot's API is, and which version of it is used."""

import re

__all__ = ["BASE_URL", "DEFAULT_API_VERSION", "check_version"]

BASE_URL = "https://api.hubapi.com"
DEFAULT_API_VERSION = "2026-09"
_FORMAT = re.compile(r"\d{4}-\d{2}(-beta)?")


def check_version(api_version: str) -> str:
    if not _FORMAT.fullmatch(api_version):
        raise ValueError(f"invalid API version {api_version!r}, expected something like '2026-09'")
    return api_version
