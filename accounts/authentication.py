from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import AuthenticationFailed


def token_expires_at(token):
    return token.created + timedelta(hours=settings.TOKEN_TTL_HOURS)


def token_is_expired(token):
    return timezone.now() >= token_expires_at(token)


def issue_token(user):
    """Return the user's token, replacing it first if it has expired.

    A still-valid token is reused, so logging in again doesn't end the user's
    other sessions.
    """
    with transaction.atomic():
        token, created = Token.objects.select_for_update().get_or_create(user=user)
        if not created and token_is_expired(token):
            token.delete()
            token = Token.objects.create(user=user)
    return token


class ExpiringTokenAuthentication(TokenAuthentication):
    """DRF token auth that also rejects tokens older than TOKEN_TTL_HOURS.

    The parent class already rejects unknown keys and inactive users.
    """

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        if token_is_expired(token):
            token.delete()
            raise AuthenticationFailed("Token has expired.", code="token_expired")
        return user, token
