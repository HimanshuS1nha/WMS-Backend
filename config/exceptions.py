"""One error shape for every API error: {"detail": str, "code": str, "fields": dict}.

`fields` maps field names to lists of messages and is empty for non-field errors.
Unhandled exceptions are left to Django (500), as with DRF's default handler.
"""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler


def _messages(detail):
    """Turn ErrorDetail values (possibly nested) into plain strings."""
    if isinstance(detail, dict):
        return {key: _messages(value) for key, value in detail.items()}
    if isinstance(detail, list):
        return [_messages(item) for item in detail]
    return str(detail)


def _first(detail):
    """First ErrorDetail found in a nested detail structure, or None."""
    if isinstance(detail, dict):
        for value in detail.values():
            found = _first(value)
            if found is not None:
                return found
        return None
    if isinstance(detail, list):
        for item in detail:
            found = _first(item)
            if found is not None:
                return found
        return None
    return detail


def _code(detail, fallback):
    return getattr(detail, "code", None) or fallback


def api_exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = exception_handler(exc, context)
    if response is None:
        return None

    detail = exc.detail
    fields = {}

    if isinstance(exc, exceptions.ValidationError):
        code = "invalid"
        message = "Invalid input."
        if isinstance(detail, dict):
            non_field = detail.get(api_settings.NON_FIELD_ERRORS_KEY)
            fields = {
                key: _messages(value)
                for key, value in detail.items()
                if key != api_settings.NON_FIELD_ERRORS_KEY
            }
            if non_field:
                first = _first(non_field)
                message, code = str(first), _code(first, code)
        else:
            first = _first(detail)
            if first is not None:
                message, code = str(first), _code(first, code)
    else:
        first = _first(detail)
        message = str(first) if first is not None else str(exc.default_detail)
        code = _code(first, exc.default_code)

    response.data = {"detail": message, "code": code, "fields": fields}
    return response
