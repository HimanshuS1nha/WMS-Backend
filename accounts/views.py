from django.contrib.auth.models import update_last_login
from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .authentication import issue_token, token_expires_at
from .models import Role, User
from .permissions import IsAdminRole
from .serializers import (
    AdminUserSerializer,
    LoginSerializer,
    SetPasswordSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)


class LoginView(APIView):
    # No authentication, so a stale token header left in the browser can't 401 a login.
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token = issue_token(user)
        update_last_login(None, user)
        return Response(
            {
                "token": token.key,
                "expires_at": token_expires_at(token),
                "user": UserSerializer(user).data,
            }
        )


class LogoutView(APIView):
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


def end_sessions(user):
    Token.objects.filter(user=user).delete()


class UserViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """User administration. PATCH only, no PUT and no DELETE: removing access
    deactivates a user so their history keeps its author.

    The API manages auditor and technician accounts only. Admin accounts, the
    caller's own included, can be listed but not changed here; they come from
    seed_demo, createsuperuser or Django admin. That also stops an admin locking
    themselves out or taking over another admin's account.
    """

    write_actions = frozenset(
        {"partial_update", "set_password", "deactivate", "reactivate"}
    )

    queryset = User.objects.order_by("username")
    lookup_value_regex = r"\d+"
    permission_classes = (IsAdminRole,)
    http_method_names = ("get", "post", "patch", "head", "options")

    def get_serializer_class(self):
        if self.action == "create":
            return UserCreateSerializer
        if self.action == "partial_update":
            return UserUpdateSerializer
        if self.action == "set_password":
            return SetPasswordSerializer
        return AdminUserSerializer

    def get_object(self):
        user = super().get_object()
        if self.action in self.write_actions and user.role == Role.ADMIN:
            raise PermissionDenied(
                "Admin accounts can't be changed through the API.",
                code="admin_account",
            )
        return user

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(AdminUserSerializer(user).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        user = self.get_object()
        serializer = SetPasswordSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user.set_password(serializer.validated_data["password"])
            user.save(update_fields=["password"])
            end_sessions(user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        user = self.get_object()
        with transaction.atomic():
            user.is_active = False
            user.save(update_fields=["is_active"])
            end_sessions(user)
        return Response(AdminUserSerializer(user).data)

    @action(detail=True, methods=["post"])
    def reactivate(self, request, pk=None):
        user = self.get_object()
        user.is_active = True
        user.save(update_fields=["is_active"])
        return Response(AdminUserSerializer(user).data)
