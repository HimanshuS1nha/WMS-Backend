import pytest
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import Role, User

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db

USERS = "/api/users/"
NEW_PASSWORD = "Fresh-Orchid-Lantern-42"


def user_url(user, suffix=""):
    return f"{USERS}{user.pk}/{suffix}"


def as_user(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client


@pytest.fixture
def admin(make_user):
    return make_user("boss", role=Role.ADMIN)


@pytest.fixture
def admin_client(api_client, admin):
    return as_user(api_client, admin)


@pytest.fixture
def other_client():
    """A second client, so a test can act as the admin and another user at once."""
    return APIClient()


@pytest.fixture
def target(make_user):
    return make_user("tech", role=Role.TECHNICIAN)


def password_errors(response):
    assert response.status_code == 400, response.content
    return " ".join(response.json()["fields"]["password"])


# Access control


def routes(user):
    return [
        ("get", USERS, None),
        ("post", USERS, {"username": "x", "password": NEW_PASSWORD, "role": "auditor"}),
        ("get", user_url(user), None),
        ("patch", user_url(user), {"first_name": "X"}),
        ("post", user_url(user, "set-password/"), {"password": NEW_PASSWORD}),
        ("post", user_url(user, "deactivate/"), None),
        ("post", user_url(user, "reactivate/"), None),
    ]


@pytest.mark.parametrize("role", [Role.AUDITOR, Role.TECHNICIAN])
def test_non_admins_get_403_on_every_user_route(api_client, make_user, target, role):
    as_user(api_client, make_user("caller", role=role))
    for method, url, data in routes(target):
        response = getattr(api_client, method)(url, data, format="json")
        assert response.status_code == 403, (method, url)
        assert response.json()["code"] == "permission_denied"
    target.refresh_from_db()
    assert target.is_active
    assert not User.objects.filter(username="x").exists()


def test_anonymous_gets_401_on_every_user_route(api_client, target):
    for method, url, data in routes(target):
        response = getattr(api_client, method)(url, data, format="json")
        assert response.status_code == 401, (method, url)


def test_put_and_delete_are_not_allowed(admin_client, target):
    assert admin_client.put(user_url(target), {}, format="json").status_code == 405
    assert admin_client.delete(user_url(target)).status_code == 405
    assert User.objects.filter(pk=target.pk).exists()


def test_unknown_user_is_404(admin_client):
    assert admin_client.get(f"{USERS}999999/").status_code == 404
    assert admin_client.get(f"{USERS}abc/").status_code == 404


# List and retrieve


def test_list_users(admin_client, admin, target):
    response = admin_client.get(USERS)
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert [u["username"] for u in body["results"]] == ["boss", "tech"]
    assert set(body["results"][0]) == {
        "id",
        "username",
        "first_name",
        "last_name",
        "role",
        "is_active",
        "last_login",
        "date_joined",
    }


def test_retrieve_user(admin_client, target):
    response = admin_client.get(user_url(target))
    assert response.status_code == 200
    assert response.json()["role"] == "technician"


# Create


@pytest.mark.parametrize("role", [Role.AUDITOR, Role.TECHNICIAN])
def test_create_user(admin_client, role):
    response = admin_client.post(
        USERS,
        {
            "username": "newbie",
            "password": NEW_PASSWORD,
            "role": role,
            "first_name": "New",
        },
        format="json",
    )
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == role
    assert body["is_active"] is True
    assert "password" not in body

    user = User.objects.get(username="newbie")
    assert user.check_password(NEW_PASSWORD)
    assert user.first_name == "New"


def test_created_user_can_log_in(admin_client, other_client):
    admin_client.post(
        USERS,
        {"username": "newbie", "password": NEW_PASSWORD, "role": "auditor"},
        format="json",
    )
    response = other_client.post(
        "/api/auth/login/",
        {"username": "newbie", "password": NEW_PASSWORD},
        format="json",
    )
    assert response.status_code == 200


def test_create_admin_is_rejected(admin_client):
    response = admin_client.post(
        USERS,
        {"username": "newbie", "password": NEW_PASSWORD, "role": "admin"},
        format="json",
    )
    assert response.status_code == 400
    assert "role" in response.json()["fields"]
    assert not User.objects.filter(username="newbie").exists()


def test_create_requires_username_password_and_role(admin_client):
    response = admin_client.post(USERS, {}, format="json")
    assert response.status_code == 400
    assert {"username", "password", "role"} <= set(response.json()["fields"])


def test_create_duplicate_username_is_rejected(admin_client, target):
    response = admin_client.post(
        USERS,
        {"username": "tech", "password": NEW_PASSWORD, "role": "auditor"},
        format="json",
    )
    assert response.status_code == 400
    assert "username" in response.json()["fields"]


@pytest.mark.parametrize(
    ("username", "password", "message"),
    [
        ("newbie", "Short-pw-11", "too short"),
        ("newbie", "Long-" + "x" * 124, "too long"),
        ("newbie", "has a space in-it", "whitespace"),
        ("newbie", "has\ttab-inside", "whitespace"),
        ("newbie", "824613579024", "entirely numeric"),
        ("newbie", "password1234", "too common"),
        ("maximiliana", "maximiliana1", "too similar"),
    ],
)
def test_create_rejects_weak_passwords(admin_client, username, password, message):
    response = admin_client.post(
        USERS,
        {"username": username, "password": password, "role": "auditor"},
        format="json",
    )
    assert message in password_errors(response)
    assert not User.objects.filter(username=username).exists()


@pytest.mark.parametrize("length", [12, 128])
def test_create_accepts_password_length_limits(admin_client, length):
    password = ("Qz7-" * 40)[:length]
    response = admin_client.post(
        USERS,
        {"username": f"len{length}", "password": password, "role": "auditor"},
        format="json",
    )
    assert response.status_code == 201, response.content


# Patch


def test_patch_role_and_names(admin_client, target):
    response = admin_client.patch(
        user_url(target),
        {"role": "auditor", "first_name": "Tess", "last_name": "Ng"},
        format="json",
    )
    assert response.status_code == 200
    target.refresh_from_db()
    assert (target.role, target.first_name, target.last_name) == (
        "auditor",
        "Tess",
        "Ng",
    )


def test_patch_cannot_change_username_or_active(admin_client, target):
    response = admin_client.patch(
        user_url(target), {"username": "renamed", "is_active": False}, format="json"
    )
    assert response.status_code == 200
    target.refresh_from_db()
    assert target.username == "tech"
    assert target.is_active


def test_patch_cannot_grant_admin(admin_client, target):
    response = admin_client.patch(user_url(target), {"role": "admin"}, format="json")
    assert response.status_code == 400
    assert "role" in response.json()["fields"]
    target.refresh_from_db()
    assert target.role == "technician"


# Set password


def test_set_password_changes_it_and_ends_sessions(admin_client, other_client, target):
    old_key = Token.objects.create(user=target).key

    response = admin_client.post(
        user_url(target, "set-password/"), {"password": NEW_PASSWORD}, format="json"
    )

    assert response.status_code == 204
    target.refresh_from_db()
    assert target.check_password(NEW_PASSWORD)
    assert not target.check_password(PASSWORD)
    assert not Token.objects.filter(user=target).exists()
    other_client.credentials(HTTP_AUTHORIZATION=f"Token {old_key}")
    assert other_client.get("/api/auth/me/").status_code == 401


def test_set_password_validates(admin_client, target):
    Token.objects.create(user=target)
    response = admin_client.post(
        user_url(target, "set-password/"), {"password": "short"}, format="json"
    )
    assert "too short" in password_errors(response)
    target.refresh_from_db()
    assert target.check_password(PASSWORD)
    assert Token.objects.filter(user=target).exists()


def test_set_password_checks_similarity_to_target(admin_client, make_user):
    user = make_user("maximiliana")
    response = admin_client.post(
        user_url(user, "set-password/"), {"password": "maximiliana1"}, format="json"
    )
    assert "too similar" in password_errors(response)


# Deactivate and reactivate


def test_deactivated_users_token_stops_working(admin_client, other_client, target):
    key = Token.objects.create(user=target).key
    other_client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
    assert other_client.get("/api/auth/me/").status_code == 200

    response = admin_client.post(user_url(target, "deactivate/"))

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert not Token.objects.filter(user=target).exists()
    assert other_client.get("/api/auth/me/").status_code == 401


def test_deactivated_user_cannot_log_in(admin_client, other_client, target):
    admin_client.post(user_url(target, "deactivate/"))
    response = other_client.post(
        "/api/auth/login/",
        {"username": "tech", "password": PASSWORD},
        format="json",
    )
    assert response.status_code == 400


def test_reactivate_restores_login(admin_client, other_client, target):
    admin_client.post(user_url(target, "deactivate/"))

    response = admin_client.post(user_url(target, "reactivate/"))

    assert response.status_code == 200
    assert response.json()["is_active"] is True
    login = other_client.post(
        "/api/auth/login/",
        {"username": "tech", "password": PASSWORD},
        format="json",
    )
    assert login.status_code == 200


# Admin accounts are read-only through the API


ADMIN_WRITES = [
    ("patch", "", {"first_name": "Changed"}),
    ("patch", "", {"role": "auditor"}),
    ("post", "set-password/", {"password": NEW_PASSWORD}),
    ("post", "deactivate/", None),
    ("post", "reactivate/", None),
]


@pytest.mark.parametrize("whose", ["own", "other"])
@pytest.mark.parametrize(("method", "suffix", "data"), ADMIN_WRITES)
def test_admin_accounts_cannot_be_changed(
    admin_client, admin, make_user, whose, method, suffix, data
):
    victim = admin if whose == "own" else make_user("boss2", role=Role.ADMIN)
    token = Token.objects.get_or_create(user=victim)[0]

    response = getattr(admin_client, method)(
        user_url(victim, suffix), data, format="json"
    )

    assert response.status_code == 403
    assert response.json()["code"] == "admin_account"
    victim.refresh_from_db()
    assert victim.role == "admin"
    assert victim.first_name == ""
    assert victim.is_active
    assert victim.check_password(PASSWORD)
    assert Token.objects.filter(pk=token.pk).exists()


def test_admin_accounts_are_still_readable(admin_client, make_user):
    other = make_user("boss2", role=Role.ADMIN)
    response = admin_client.get(user_url(other))
    assert response.status_code == 200
    assert response.json()["role"] == "admin"
