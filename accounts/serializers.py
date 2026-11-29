from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.fields import get_error_detail

from .models import Role, User


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "username", "first_name", "last_name", "role")


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)

    def validate(self, attrs):
        # authenticate() returns None for a wrong password, an unknown username and
        # an inactive user alike, so the response never says which one it was.
        user = authenticate(
            request=self.context.get("request"),
            username=attrs["username"],
            password=attrs["password"],
        )
        if user is None:
            raise serializers.ValidationError(
                "Invalid username or password.", code="invalid_credentials"
            )
        attrs["user"] = user
        return attrs


# User administration (admin role only)

ASSIGNABLE_ROLES = (Role.AUDITOR, Role.TECHNICIAN)


def _check_password(password, user):
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"password": get_error_detail(exc)}) from None


class AdminUserSerializer(serializers.ModelSerializer):
    # Admin accounts come from seed_demo or createsuperuser, never from the API.
    role = serializers.ChoiceField(
        choices=[(r.value, r.label) for r in ASSIGNABLE_ROLES]
    )

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "first_name",
            "last_name",
            "role",
            "is_active",
            "last_login",
            "date_joined",
        )
        read_only_fields = ("id", "is_active", "last_login", "date_joined")


class UserCreateSerializer(AdminUserSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    class Meta(AdminUserSerializer.Meta):
        fields = AdminUserSerializer.Meta.fields + ("password",)

    def validate(self, attrs):
        candidate = User(**{k: v for k, v in attrs.items() if k != "password"})
        _check_password(attrs["password"], candidate)
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class UserUpdateSerializer(AdminUserSerializer):
    class Meta(AdminUserSerializer.Meta):
        read_only_fields = AdminUserSerializer.Meta.read_only_fields + ("username",)

    def validate_role(self, value):
        request = self.context["request"]
        if self.instance.pk == request.user.pk and value != self.instance.role:
            raise serializers.ValidationError(
                "You can't change your own role.", code="self_role_change"
            )
        return value


class SetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False)

    def validate(self, attrs):
        _check_password(attrs["password"], self.context["user"])
        return attrs
