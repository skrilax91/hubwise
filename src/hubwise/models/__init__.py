"""Typed models of CRM records."""

from hubwise.models.base import CrmObject, ObjectRef, Prop
from hubwise.models.filters import Filter, Sort
from hubwise.models.schema import (
    Owner,
    Pipeline,
    PipelineStage,
    PropertyDefinition,
    PropertyGroup,
    PropertyOption,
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
    "Owner",
    "Pipeline",
    "PipelineStage",
    "Prop",
    "PropertyDefinition",
    "PropertyGroup",
    "PropertyOption",
    "Sort",
    "Team",
    "Ticket",
]
