"""Role checks for DRF views. See the roles table in plan.md.

Each class also requires an authenticated user, so a view can use one on its own in
place of the default IsAuthenticated. Anonymous requests get 401, wrong roles get 403.
"""

from rest_framework.permissions import BasePermission

from .models import Role


class HasRole(BasePermission):
    roles = frozenset()

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role in self.roles)


class IsAdminRole(HasRole):
    roles = frozenset({Role.ADMIN})


class CanOperateStock(HasRole):
    """Load and unload."""

    roles = frozenset({Role.ADMIN, Role.TECHNICIAN})


class CanViewDashboard(HasRole):
    """Dashboard and movement log."""

    roles = frozenset({Role.ADMIN, Role.AUDITOR})
