import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import Role, User

PASSWORD = "correct-horse-battery"

# EVAL_* values used by the seed and reset tests: role -> (username, password).
DEMO = {
    "ADMIN": ("demo_admin", "Admin-Demo-Pass-01"),
    "AUDITOR": ("demo_auditor", "Auditor-Demo-Pass-01"),
    "TECHNICIAN": ("demo_tech", "Tech-Demo-Pass-01"),
}


@pytest.fixture(autouse=True)
def _test_settings(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    # Throttle counters live in the cache, so each test starts with a clean slate.
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def make_user(db):
    def make(username="user", role=Role.TECHNICIAN, password=PASSWORD, **extra):
        return User.objects.create_user(
            username=username, password=password, role=role, **extra
        )

    return make


@pytest.fixture
def tech_user(make_user):
    return make_user("tech1", role=Role.TECHNICIAN)


@pytest.fixture
def auditor_user(make_user):
    return make_user("auditor1", role=Role.AUDITOR)


@pytest.fixture
def admin_user(make_user):
    return make_user("admin1", role=Role.ADMIN)


@pytest.fixture
def client_as(db):
    """client_as(user) returns a fresh APIClient authenticated as that user."""
    from rest_framework.authtoken.models import Token

    def make(user):
        client = APIClient()
        token, _ = Token.objects.get_or_create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        return client

    return make


@pytest.fixture
def role_users(tech_user, auditor_user, admin_user):
    return {
        Role.TECHNICIAN: tech_user,
        Role.AUDITOR: auditor_user,
        Role.ADMIN: admin_user,
    }


@pytest.fixture
def eval_env(monkeypatch):
    for role, (username, password) in DEMO.items():
        monkeypatch.setenv(f"EVAL_{role}_USERNAME", username)
        monkeypatch.setenv(f"EVAL_{role}_PASSWORD", password)
