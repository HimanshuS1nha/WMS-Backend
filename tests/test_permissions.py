from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser

from accounts.models import Role, User
from accounts.permissions import CanOperateStock, CanViewDashboard, IsAdminRole

ALLOWED = {
    IsAdminRole: {Role.ADMIN},
    CanOperateStock: {Role.ADMIN, Role.TECHNICIAN},
    CanViewDashboard: {Role.ADMIN, Role.AUDITOR},
}


def check(permission_class, user):
    request = SimpleNamespace(user=user)
    return permission_class().has_permission(request, view=None)


@pytest.mark.parametrize("permission_class", ALLOWED)
@pytest.mark.parametrize("role", Role.values)
def test_role_matrix(permission_class, role):
    user = User(username="u", role=role)
    assert check(permission_class, user) == (role in ALLOWED[permission_class])


@pytest.mark.parametrize("permission_class", ALLOWED)
def test_anonymous_is_denied(permission_class):
    assert check(permission_class, AnonymousUser()) is False
