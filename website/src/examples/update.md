```python
class Lead(Contact):
    score: Prop[int] = Prop("lead_score")


def add_point(hs: Client, lead: Lead) -> None:
    lead.score = (lead.score or 0) + 1
    hs.objects(Lead).update(lead)
```

```json title="What HubSpot receives"
PATCH /crm/objects/2026-09/contacts/123

{
  "properties": {
    "lead_score": "51"
  }
}
```
