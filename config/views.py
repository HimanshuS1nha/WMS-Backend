from django.db import DatabaseError, connection
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthView(APIView):
    """Public readiness check. Pings the database so "ok" means the API can serve."""

    # No authentication at all, so a stale or bad token header can't turn this into a 401.
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except DatabaseError:
            return Response({"status": "error"}, status=503)
        return Response({"status": "ok"})
