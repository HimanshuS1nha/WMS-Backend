from rest_framework import status
from rest_framework.exceptions import APIException


class Conflict(APIException):
    """The request was valid but the warehouse state doesn't allow it right now."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "The warehouse changed. Refresh and try again."
    default_code = "conflict"
