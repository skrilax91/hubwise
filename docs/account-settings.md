# Properties, pipelines and owners

Methods that depend on an object type accept a model, such as `Contact`, or its name in the API, such as `"contacts"` or `"2-1234567"`.

## Properties

```python
from hubwise import Client, Contact, PropertyDefinition, PropertyOption

with Client("token") as hs:
    for definition in hs.properties.list(Contact):
        print(definition.name, definition.type)

    hs.properties.create(
        Contact,
        PropertyDefinition(
            name="favorite_color",
            label="Favorite color",
            type="enumeration",
            field_type="select",
            group_name="contactinformation",
            options=[PropertyOption(value="red", label="Red"), PropertyOption(value="blue", label="Blue")],
        ),
    )
    hs.properties.update(Contact, "favorite_color", label="Preferred color")
    hs.properties.archive(Contact, "favorite_color")
```

See HubSpot's [properties guide](https://developers.hubspot.com/docs/api-reference/latest/crm/properties/guide) for the valid combinations of `type` and `field_type`. A `bool` property needs two options, with the values `"true"` and `"false"`.

> [!WARNING]
> To add an option, pass the existing ones too. HubSpot overwrites the fields it receives, so an option you leave out may be lost.

```python
from hubwise import Client, Contact, PropertyOption

with Client("token") as hs:
    color = hs.properties.get(Contact, "favorite_color")
    options = [*color.options, PropertyOption(value="green", label="Green")]
    hs.properties.update(Contact, "favorite_color", options=options)
```

Sensitive properties are only listed on request, with `data_sensitivity="sensitive"` or `"highly_sensitive"`.

### Copy properties to another account

A definition read from one account can be created in another. `create_many` works like the other [batch methods](batches.md), so check its result:

```python
from hubwise import Client, Contact

with Client("source token") as source, Client("target token") as target:
    existing = {group.name for group in target.properties.list_groups(Contact)}
    for group in source.properties.list_groups(Contact):
        if group.name not in existing:
            target.properties.create_group(Contact, name=group.name, label=group.label)

    custom = [item for item in source.properties.list(Contact) if not item.hubspot_defined]
    target.properties.create_many(Contact, custom).raise_for_failures()
```

## Pipelines

```python
from hubwise import Client, Deal, PipelineStage

with Client("token") as hs:
    pipeline = hs.pipelines.create(
        Deal,
        label="Partners",
        stages=[
            PipelineStage(label="Contacted", metadata={"probability": "0.2"}),
            PipelineStage(label="Won", metadata={"probability": "1.0"}),
            PipelineStage(label="Lost", metadata={"probability": "0.0"}),
        ],
    )

    won = pipeline.stage("Won")
    hs.objects(Deal).create(Deal(name="Acme", pipeline=pipeline.id, stage=won.id))
```

- Deal stages need a `probability`. Ticket stages accept a `ticketState`, `"OPEN"` or `"CLOSED"`.
- `update` changes the pipeline itself. For its stages, use `create_stage`, `update_stage` and `archive_stage`.
- `update_stage` always needs `metadata`, even to change only the label.

Deleting a pipeline or a stage that records still use raises `BadRequestError`. Move the records first, or pass `force=True` to delete it anyway.

> [!WARNING]
> Do not rely on this protection right after assigning records. HubSpot takes several seconds to notice them, and accepts the deletion in the meantime.

## Owners

Owners are the users you can assign records to. They are read-only.

```python
from hubwise import Client, Contact

with Client("token") as hs:
    jane = next(hs.owners.list(email="jane@example.com"), None)
    if jane:
        hs.objects(Contact).update(Contact(id="123", owner_id=jane.id))
```

Assign records with `owner.id`, not `owner.user_id`. Deactivated owners are listed with `archived=True`.
