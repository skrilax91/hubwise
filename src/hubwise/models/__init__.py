"""Typed models of CRM records."""

from hubwise.models.base import CrmObject, ObjectRef, Prop, PropertyVersion
from hubwise.models.filters import Filter, Sort
from hubwise.models.schema import (
    ObjectSchema,
    Owner,
    Pipeline,
    PipelineStage,
    PropertyDefinition,
    PropertyGroup,
    PropertyOption,
    RecordList,
    SchemaAssociation,
    SchemaLabels,
    Team,
)
from hubwise.models.standard import Company, Contact, Deal, Ticket

__all__ = [
    "Company",
    "Contact",
    "CrmObject",
    "Deal",
    "Filter",
    "ObjectRef",
    "ObjectSchema",
    "Owner",
    "Pipeline",
    "PipelineStage",
    "Prop",
    "PropertyDefinition",
    "PropertyGroup",
    "PropertyOption",
    "PropertyVersion",
    "RecordList",
    "SchemaAssociation",
    "SchemaLabels",
    "Sort",
    "Team",
    "Ticket",
]
