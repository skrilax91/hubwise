"""Users, roles and teams. Roles and teams cannot be made through the API: the account needs one of each."""

import pytest

from hubwise import Client, ConflictError, NotFoundError


def test_users(hs: Client, unique: str) -> None:
    users, email = hs.users, f"{unique}@example.com"
    user = users.create(email, first_name="Test")
    try:
        assert (user.email, user.super_admin) == (email, False)
        assert users.get(user.id).seat_names
        assert users.get_by_email(email.upper()).id == user.id
        assert user.id in {item.id for item in users.list()}
        with pytest.raises(ConflictError):
            users.create(email)

        roles, teams = users.roles(), users.teams()
        if not roles or not teams:
            pytest.skip("the account needs a role and a team")
        users.update(user.id, role_id=roles[0].id, primary_team_id=teams[0].id)
        changed = users.get(user.id)
        assert (changed.role_ids, changed.primary_team_id) == ((roles[0].id,), teams[0].id)
        assert user.id in next(team for team in users.teams() if team.id == teams[0].id).user_ids
        users.update(user.id, role_id=None)
        assert users.get(user.id).role_ids == ()
    finally:
        users.delete(user.id)
    users.delete(user.id)
    with pytest.raises(NotFoundError):
        users.get(user.id)
