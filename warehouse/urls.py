from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    DashboardView,
    LocationViewSet,
    MovementViewSet,
    PalletViewSet,
    ShuttleView,
)

router = SimpleRouter()
router.register("locations", LocationViewSet, basename="location")
router.register("pallets", PalletViewSet, basename="pallet")
router.register("movements", MovementViewSet, basename="movement")

urlpatterns = [
    path("shuttle/", ShuttleView.as_view(), name="shuttle"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    *router.urls,
]
