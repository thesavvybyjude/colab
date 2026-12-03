import pytest


@pytest.fixture
def make_user(django_user_model):
    """make_user("ada", "ops", "events") -> a user holding those roles (via grants)."""
    from accounts.models import RoleGrant

    def make(username, *roles, primary="member", **kw):
        u = django_user_model.objects.create_user(
            username=username,
            password="a-long-test-password",
            role=primary,
            first_name=kw.pop("first_name", username.title()),
            **kw,
        )
        for r in roles:
            RoleGrant.objects.create(user=u, role=r)
        return u

    return make


@pytest.fixture
def login(client):
    def as_(user):
        client.force_login(user)
        return client

    return as_
