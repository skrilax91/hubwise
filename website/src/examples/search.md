```python
leads = hs.objects(Lead)
hot = leads.search(
    Lead.score >= 50,
    Lead.email.is_known(),
)
for lead in hot:  # not capped at 10,000
    print(lead.email, lead.score)
```

```json title="What HubSpot receives"
POST /crm/objects/2026-09/contacts/search

{
  "filterGroups": [{
    "filters": [
      {
        "propertyName": "lead_score",
        "operator": "GTE",
        "value": "50"
      },
      {"propertyName": "email", "operator": "HAS_PROPERTY"}
    ]
  }],
  "sorts": [{
    "propertyName": "hs_object_id",
    "direction": "ASCENDING"
  }],
  "properties": ["email", "lead_score", …],
  "limit": 200
}
```
