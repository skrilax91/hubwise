```python
jane = ObjectRef("contacts", "123")  # or a contact
acme = ObjectRef("companies", "456")

hs.associations.create(jane, acme)
```

```json title="What HubSpot receives"
PUT /crm/objects/2026-09/contacts/123/associations/default/companies/456
```
