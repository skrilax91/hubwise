"""Ready-made models with the most common properties. Subclass them to add your own."""

from datetime import datetime
from decimal import Decimal

from hubwise.models.base import CrmObject, Prop

__all__ = ["Company", "Contact", "Deal", "Ticket"]


class Contact(CrmObject, object_type="contacts"):
    """A person."""

    email: Prop[str]
    firstname: Prop[str]
    lastname: Prop[str]
    phone: Prop[str]
    lifecyclestage: Prop[str]
    owner_id: Prop[str] = Prop("hubspot_owner_id")


class Company(CrmObject, object_type="companies"):
    """An organization."""

    name: Prop[str]
    domain: Prop[str]
    phone: Prop[str]
    city: Prop[str]
    country: Prop[str]
    industry: Prop[str]
    owner_id: Prop[str] = Prop("hubspot_owner_id")


class Deal(CrmObject, object_type="deals"):
    """A sales opportunity."""

    name: Prop[str] = Prop("dealname")
    amount: Prop[Decimal]
    pipeline: Prop[str]
    stage: Prop[str] = Prop("dealstage")
    close_date: Prop[datetime] = Prop("closedate")
    owner_id: Prop[str] = Prop("hubspot_owner_id")


class Ticket(CrmObject, object_type="tickets"):
    """A support request."""

    subject: Prop[str]
    content: Prop[str]
    pipeline: Prop[str] = Prop("hs_pipeline")
    stage: Prop[str] = Prop("hs_pipeline_stage")
    priority: Prop[str] = Prop("hs_ticket_priority")
    owner_id: Prop[str] = Prop("hubspot_owner_id")
