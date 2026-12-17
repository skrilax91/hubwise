"""Email resources."""

from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise.email.subscriptions import (
    AsyncEmailSubscriptions,
    EmailSubscriptions,
    LegalBasis,
    OptOut,
    OptOutStatus,
    Subscriber,
    SubscriptionChange,
    SubscriptionState,
    SubscriptionStatus,
    SubscriptionTranslation,
    SubscriptionType,
)

__all__ = [
    "AsyncEmail",
    "AsyncEmailSubscriptions",
    "Email",
    "EmailSubscriptions",
    "LegalBasis",
    "OptOut",
    "OptOutStatus",
    "Subscriber",
    "SubscriptionChange",
    "SubscriptionState",
    "SubscriptionStatus",
    "SubscriptionTranslation",
    "SubscriptionType",
]


class Email:
    """Everything about emails. Get it from :attr:`hubwise.Client.email`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self.subscriptions = EmailSubscriptions(transport, api_version)


class AsyncEmail:
    """Everything about emails. Get it from :attr:`hubwise.AsyncClient.email`."""

    def __init__(self, transport: AsyncTransport, api_version: str, max_concurrency: int) -> None:
        self.subscriptions = AsyncEmailSubscriptions(transport, api_version, max_concurrency)
