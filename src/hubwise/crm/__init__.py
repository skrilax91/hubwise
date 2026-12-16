"""CRM resources."""

from hubwise.crm.associations import Association, Associations, AssociationType, AsyncAssociations
from hubwise.crm.batch import BatchFailure, BatchResult
from hubwise.crm.objects import AsyncObjects, Objects

__all__ = [
    "Association",
    "AssociationType",
    "Associations",
    "AsyncAssociations",
    "AsyncObjects",
    "BatchFailure",
    "BatchResult",
    "Objects",
]
