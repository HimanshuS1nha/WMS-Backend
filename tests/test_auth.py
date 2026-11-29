from datetime import timedelta

import pytest
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.authtoken.models import Token

from accounts.models import Role

from .conftest import PASSWORD

LOGIN = "/api/auth/login/"
LOGOUT = "/api/auth/logout/"
ME = "/api/auth/me/"

GENERIC_LOGIN_ERROR = {
    "detail": "Invalid username or password.",
    "code": "invalid_credentials",
    "fields": {},
}

pytestmark = pytest.mark.django_db


def login(client, username, password=PASSWORD):
    return client.post(
        LOGIN, {"username": username, "password": password}, format="json"
    )


def authed(client, key):
    client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
    return client


def age_token(token, hours):
    Token.objects.filter(pk=token.pk).update(
        created=timezone.now() - timedelta(hours=hours)
    )


# Login


def test_login_returns_token_expiry_and_user(api_client, make_user, settings):
    user = make_user("alice", role=Role.AUDITOR, first_name="Alice")

    response = login(api_client, "alice")

    assert response.status_code == 200
    body = response.json()
    token = Token.objects.get(user=user)
    assert body["token"] == token.key
    assert parse_datetime(body["expires_at"]) == token.created + timedelta(
        hours=settings.TOKEN_TTL_HOURS
    )
    assert body["user"] == {
        "id": user.pk,
        "username": "alice",
        "first_name": "Alice",
        "last_name": "",
        "role": "auditor",
    }
    user.refresh_from_db()
    assert user.last_login is not None


def test_login_reuses_a_valid_token(api_client, make_user):
    make_user("alice")
    first = login(api_client, "alice").json()["token"]
    second = login(api_client, "alice").json()["token"]
    assert first == second


def test_login_replaces_an_expired_token(api_client, make_user, settings):
    user = make_user("alice")
    old = Token.objects.create(user=user)
    age_token(old, settings.TOKEN_TTL_HOURS + 1)

    response = login(api_client, "alice")

    assert response.status_code == 200
    assert response.json()["token"] != old.key
    assert not Token.objects.filter(key=old.key).exists()


def test_login_wrong_password_is_generic_400(api_client, make_user):
    make_user("alice")
    response = login(api_client, "alice", "wrong-password-123")
    assert response.status_code == 400
    assert response.json() == GENERIC_LOGIN_ERROR


def test_login_unknown_user_is_generic_400(api_client, db):
    response = login(api_client, "nobody")
    assert response.status_code == 400
    assert response.json() == GENERIC_LOGIN_ERROR


def test_login_inactive_user_is_generic_400(api_client, make_user):
    make_user("alice", is_active=False)
    response = login(api_client, "alice")
    assert response.status_code == 400
    assert response.json() == GENERIC_LOGIN_ERROR
    assert not Token.objects.exists()


def test_login_missing_fields_are_field_errors(api_client, db):
    response = api_client.post(LOGIN, {}, format="json")
    assert response.status_code == 400
    assert set(response.json()["fields"]) == {"username", "password"}


def test_login_ignores_a_stale_token_header(api_client, make_user):
    make_user("alice")
    authed(api_client, "not-a-real-token")
    assert login(api_client, "alice").status_code == 200


def test_login_is_throttled_per_ip(api_client, make_user):
    make_user("alice")
    for _ in range(10):
        assert login(api_client, "alice", "wrong-password-123").status_code == 400
    response = login(api_client, "alice")
    assert response.status_code == 429
    assert response.json()["code"] == "throttled"


# Token authentication


def test_me_returns_current_user(api_client, make_user):
    user = make_user("alice", role=Role.ADMIN)
    token = Token.objects.create(user=user)

    response = authed(api_client, token.key).get(ME)

    assert response.status_code == 200
    assert response.json()["username"] == "alice"
    assert response.json()["role"] == "admin"


def test_me_without_token_is_401(api_client, db):
    response = api_client.get(ME)
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Token"


def test_unknown_token_is_401(api_client, db):
    assert authed(api_client, "0" * 40).get(ME).status_code == 401


def test_expired_token_is_401_and_deleted(api_client, make_user, settings):
    user = make_user("alice")
    token = Token.objects.create(user=user)
    age_token(token, settings.TOKEN_TTL_HOURS)

    response = authed(api_client, token.key).get(ME)

    assert response.status_code == 401
    assert response.json()["code"] == "token_expired"
    assert not Token.objects.filter(pk=token.pk).exists()


def test_token_just_inside_ttl_still_works(api_client, make_user, settings):
    user = make_user("alice")
    token = Token.objects.create(user=user)
    age_token(token, settings.TOKEN_TTL_HOURS - 0.01)
    assert authed(api_client, token.key).get(ME).status_code == 200


def test_inactive_user_token_is_401(api_client, make_user):
    user = make_user("alice")
    token = Token.objects.create(user=user)
    user.is_active = False
    user.save()

    assert authed(api_client, token.key).get(ME).status_code == 401


# Logout


def test_logout_deletes_the_token(api_client, make_user):
    make_user("alice")
    key = login(api_client, "alice").json()["token"]
    authed(api_client, key)

    response = api_client.post(LOGOUT)

    assert response.status_code == 204
    assert not Token.objects.filter(key=key).exists()
    assert api_client.get(ME).status_code == 401


def test_logout_without_token_is_401(api_client, db):
    assert api_client.post(LOGOUT).status_code == 401
