# Properties, custom objects, pipelines and owners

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

:::warning

To add an option, pass the existing ones too. HubSpot overwrites the fields it receives, so an option you leave out may be lost.

:::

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

## Custom objects

`hs.schemas` manages the custom objects themselves. For their records, declare a [model](models.md) and use `hs.objects` as for contacts.

```python
from hubwise import Client, Contact, PropertyDefinition

with Client("token") as hs:
    car = hs.schemas.create(
        name="car",
        singular="Car",
        plural="Cars",
        properties=[
            PropertyDefinition(name="plate", label="Plate", type="string", field_type="text", has_unique_value=True),
            PropertyDefinition(name="color", label="Color", type="string", field_type="text"),
        ],
        primary_display_property="plate",
        required_properties=["plate"],
        associated_objects=[Contact],
    )
    print(car.object_type_id)  # such as 2-1234567: this is what identifies the object in the API

    hs.schemas.update(car.object_type_id, plural="Company cars", secondary_display_properties=["color"])
```

- The `name` cannot be changed later. Names and labels must be unique in the account.
- `associated_objects` are the types whose records can be linked to yours: see [relations](#relations-with-other-objects).
- `update` replaces the lists it receives. To add or change a property, use `hs.properties` with the ID of the object.
- HubSpot applies changes with a delay: `list` is up to date after a few seconds, but `get` may return the previous version for several minutes. The answers of `create` and `update` are always right.

If the name is taken, `create` raises `ConflictError`. HubSpot itself does not refuse: it overwrites the settings of the existing object. hubwise therefore checks the existing names first, which takes one more request. It cannot notice an object created a few seconds ago, so do not create the same object from two programs at once.

### Relations with other objects

Records can only be linked if their types are related. `associated_objects` relates your object to others when you create it. To do it later:

```python
from hubwise import Client, Deal

with Client("token") as hs:
    relation = hs.schemas.add_association("2-1234567", Deal)
    hs.schemas.remove_association("2-1234567", relation.id)  # refused if records are still linked
```

- This does not link any record: use [`hs.associations`](associations.md) for that.
- Activities, such as notes, tasks and calls, are always related to your object.
- The other type can be a custom object too. HubSpot then refuses to delete it until you remove the relation.

:::note

HubSpot accepts these two calls but does not list them in its reference, so it may change them without notice.

:::

### Delete a custom object

```python
from hubwise import Client

with Client("token") as hs:
    hs.schemas.archive("2-1234567")  # refused if the object still has records
    hs.schemas.purge("2-1234567")  # deletes it for good
```

:::warning

Creating an object with the name of an archived one also deletes the archived one for good.

:::

### Copy a custom object to another account

```python
from hubwise import Client, Contact

with Client("sandbox token") as sandbox, Client("production token") as production:
    car = next(schema for schema in sandbox.schemas.list() if schema.name == "car")
    production.schemas.create(
        name=car.name,
        singular=car.labels.singular,
        plural=car.labels.plural,
        properties=[item for item in car.properties if not item.hubspot_defined],
        primary_display_property=car.primary_display_property,
        secondary_display_properties=car.secondary_display_properties,
        required_properties=car.required_properties,
        searchable_properties=car.searchable_properties,
        associated_objects=[Contact],
    )
```

The new object has another ID: see [how to use the same code in both accounts](models.md#sandbox-and-production).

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

:::warning

Do not rely on this protection right after assigning records. HubSpot takes several seconds to notice them, and accepts the deletion in the meantime.

:::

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
