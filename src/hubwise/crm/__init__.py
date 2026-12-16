"""CRM resources."""

from hubwise.crm.associations import Association, Associations, AssociationType, AsyncAssociations
from hubwise.crm.batch import BatchFailure, BatchResult
from hubwise.crm.objects import AsyncObjects, Objects
from hubwise.crm.owners import AsyncOwners, Owners
from hubwise.crm.pipelines import AsyncPipelines, Pipelines
from hubwise.crm.properties import AsyncProperties, Properties

__all__ = [
    "Association",
    "AssociationType",
    "Associations",
    "AsyncAssociations",
    "AsyncObjects",
    "AsyncOwners",
    "AsyncPipelines",
    "AsyncProperties",
    "BatchFailure",
    "BatchResult",
    "Objects",
    "Owners",
    "Pipelines",
    "Properties",
]
