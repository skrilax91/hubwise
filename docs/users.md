# Users and teams

`hs.users` manages the people who can log in to the account. The token needs the `settings.users.read` and `settings.users.write` scopes, and `settings.users.teams.read` for teams.

A user is not an owner. To assign records to someone, use their owner from `hs.owners`: see [owners](account-settings.md#owners).

## Read users

```python
from hubwise import Client

hs = Client("pat-...")

for user in hs.users.list():
    print(user.email, user.role_ids, user.seat_names)

jane = hs.users.get_by_email("jane@example.com")
same = hs.users.get(jane.id)
```

An unknown ID or email raises `NotFoundError`. The case of the email does not matter.

## Invite, change and remove

```python
from hubwise import Client

hs = Client("pat-...")

jane = hs.users.create("jane@example.com", first_name="Jane", send_welcome_email=True)
hs.users.update(jane.id, role_id="3", primary_team_id="11", secondary_team_ids=["12"])
hs.users.delete(jane.id)
```

`create` raises `ConflictError` if the email is already a user. Without `send_welcome_email=True`, HubSpot sends no email.

`update` sends only what you pass, and returns nothing: HubSpot's answer leaves out the names. Read the user again with `get` if you need it. HubSpot refuses to rename someone who has not accepted their invitation yet.

`role_id=None` removes the role. A team cannot be taken away through the API, because HubSpot ignores it, so an empty `secondary_team_ids` raises a `ValueError`.

`delete` does nothing if the user is already gone.

## Roles and teams

```python
from hubwise import Client

hs = Client("pat-...")

sales_rep = next(role for role in hs.users.roles() if role.name == "Sales rep")
sales = next(team for team in hs.users.teams() if team.name == "Sales")
print(sales.user_ids, sales.secondary_user_ids)
```

Roles and teams are made in the settings of the account: the API can only read them and give them to users. An unknown team is refused with a `BadRequestError`, and so is an unknown role.
