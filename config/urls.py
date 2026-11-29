from django.contrib import admin
from django.urls import path

from config.views import HealthView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("admin/", admin.site.urls),
]

handler404 = "config.exceptions.handler404"
handler500 = "config.exceptions.handler500"
