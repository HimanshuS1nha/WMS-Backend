import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import Role, User

PASSWORD = "correct-horse-battery"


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
