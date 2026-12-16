# Searching

Compare the properties of a model to build filters. Several filters must all match.

```python
from hubwise import Client, Contact, Prop


class Lead(Contact):
    score: Prop[int] = Prop("lead_score")


with Client("token") as hs:
    for lead in hs.objects(Lead).search(Lead.score >= 50, Lead.email.contains("*@example.com")):
        print(lead.email)
```

| Filter | Matches |
| --- | --- |
| `==`, `!=`, `<`, `<=`, `>`, `>=` | a comparison |
| `.between(low, high)` | a range, bounds included |
| `.in_(values)`, `.not_in(values)` | any, or none, of the values |
| `.is_known()`, `.is_unknown()` | records with, or without, a value |
| `.contains(word)`, `.not_contains(word)` | a word, with `*` as a wildcard |

Combine filters with `&` and `|`, and put parentheses around comparisons:

```python
from hubwise import Contact

filters = (Contact.firstname == "Jane") | (Contact.lastname == "Doe")
```

`search` also accepts `query` for a full-text search, and `limit`. Use `count(...)` to get the number of matches without fetching them.

## Large result sets

HubSpot returns at most 10,000 results per search. hubwise goes further: it sorts by record ID and starts each page after the last ID seen. This also makes it safe to modify records while you iterate.

This is not possible in two cases, where the search raises `SearchLimitError` at 10,000 results:

- you ask for a specific order, with `sort=Contact.lastname.asc()`
- the filter is so large that HubSpot accepts no additional condition

## Good to know

- HubSpot accepts 5 groups of alternatives, 6 conditions per group and 18 in total. `(a | b) & (c | d)` makes 4 groups.
- With `in_` and `not_in` on text properties, HubSpot expects lowercase values.
- A record created or modified a moment ago may not appear yet.
- Searches have their own quota of 5 requests per second. To read records by ID, `get_many` is much faster.
