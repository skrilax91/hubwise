"""A typed, fast, object-oriented Python SDK for HubSpot. Not affiliated with HubSpot, Inc."""

from importlib.metadata import version

from hubwise.auth import AsyncTokenProvider, TokenProvider
from hubwise.client import DEFAULT_API_VERSION, AsyncClient, Client
from hubwise.crm import Association, AssociationType, BatchFailure, BatchResult
from hubwise.errors import (
    APIConnectionError,
    APIError,
    APIStatusError,
    AuthenticationError,
    BadRequestError,
    BatchError,
    ConflictError,
    HubwiseError,
    NotFoundError,
    PermissionDeniedError,
    PropertyDecodeError,
    RateLimitError,
    ResponseDecodeError,
    SearchLimitError,
    ServerError,
)
from hubwise.models import (
    Company,
    Contact,
    CrmObject,
    Deal,
    Filter,
    ObjectRef,
    Owner,
    Pipeline,
    PipelineStage,
    Prop,
    PropertyDefinition,
    PropertyGroup,
    PropertyOption,
    Sort,
    Team,
    Ticket,
)
from hubwise.oauth import AsyncOAuthApp, OAuthApp, OAuthTokens, TokenInfo
from hubwise.ratelimit import AsyncRateLimiter, InMemoryRateLimiter, RateLimiter, RateLimits
from hubwise.retry import RetryPolicy

__version__ = version("hubwise")

__all__ = [
    "DEFAULT_API_VERSION",
    "APIConnectionError",
    "APIError",
    "APIStatusError",
    "Association",
    "AssociationType",
    "AsyncClient",
    "AsyncOAuthApp",
    "AsyncRateLimiter",
    "AsyncTokenProvider",
    "AuthenticationError",
    "BadRequestError",
    "BatchError",
    "BatchFailure",
    "BatchResult",
    "Client",
    "Company",
    "ConflictError",
    "Contact",
    "CrmObject",
    "Deal",
    "Filter",
    "HubwiseError",
    "InMemoryRateLimiter",
    "NotFoundError",
    "OAuthApp",
    "OAuthTokens",
    "ObjectRef",
    "Owner",
    "PermissionDeniedError",
    "Pipeline",
    "PipelineStage",
    "Prop",
    "PropertyDecodeError",
    "PropertyDefinition",
    "PropertyGroup",
    "PropertyOption",
    "RateLimitError",
    "RateLimiter",
    "RateLimits",
    "ResponseDecodeError",
    "RetryPolicy",
    "SearchLimitError",
    "ServerError",
    "Sort",
    "Team",
    "Ticket",
    "TokenInfo",
    "TokenProvider",
]
