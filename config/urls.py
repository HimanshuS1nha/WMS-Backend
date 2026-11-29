from django.contrib import admin
from django.urls import include, path

from config.views import HealthView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("api/", include("accounts.urls")),
    path("api/", include("warehouse.urls")),
    path("admin/", admin.site.urls),
]

handler404 = "config.exceptions.handler404"
handler500 = "config.exceptions.handler500"
