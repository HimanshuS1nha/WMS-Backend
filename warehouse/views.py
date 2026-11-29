from django.db.models import Prefetch, Q
from django.http import Http404
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import CanOperateStock, CanViewDashboard

from . import services
from .dashboard import build_dashboard
from .models import Location, Movement, MovementKind, Pallet, PalletStatus, Shuttle
from .serializers import (
    LoadSerializer,
    LocationSerializer,
    MovementSerializer,
    PalletDetailSerializer,
    PalletSerializer,
    ShuttleSerializer,
    UnloadSerializer,
)


class LocationViewSet(viewsets.ReadOnlyModelViewSet):
    """The map. Not paginated: there are always 25 locations, and the UI polls this."""

    queryset = Location.objects.with_current_pallet()
    serializer_class = LocationSerializer
    pagination_class = None
    lookup_field = "code"
    lookup_value_regex = "[A-Ea-e][1-5]"

    def get_object(self):
        self.kwargs["code"] = self.kwargs["code"].upper()
        return super().get_object()

    @action(detail=True, methods=["post"], permission_classes=[CanOperateStock])
    def unload(self, request, code=None):
        serializer = UnloadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pallet = services.unload_pallet(
            user=request.user,
            code=code,
            pallet_id=serializer.validated_data["pallet_id"],
        )
        pallet = Pallet.objects.select_related(
            "location", "loaded_by", "unloaded_by"
        ).get(pk=pallet.pk)
        return Response(PalletSerializer(pallet).data)


class PalletViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """`?status=stored|unloaded` and `?search=` (pallet number, barcode, product)."""

    lookup_value_regex = r"\d+"

    def get_serializer_class(self):
        if self.action == "retrieve":
            return PalletDetailSerializer
        return PalletSerializer

    def get_queryset(self):
        queryset = Pallet.objects.select_related("location", "loaded_by", "unloaded_by")
        if self.action == "retrieve":
            return queryset.prefetch_related(
                Prefetch(
                    "movements",
                    queryset=Movement.objects.select_related(
                        "location", "performed_by"
                    ).order_by("created_at", "id"),
                )
            )
        if self.action != "list":
            return queryset

        params = self.request.query_params
        status = params.get("status", "").strip()
        if status:
            if status not in PalletStatus.values:
                raise ValidationError(
                    {"status": [f"Must be one of: {', '.join(PalletStatus.values)}."]}
                )
            queryset = queryset.filter(status=status)

        search = params.get("search", "").strip()
        if search:
            queryset = queryset.filter(
                Q(pallet_number__icontains=search)
                | Q(barcode__icontains=search)
                | Q(product_name__icontains=search)
            )
        return queryset

    @action(detail=False, methods=["post"], permission_classes=[CanOperateStock])
    def load(self, request):
        serializer = LoadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pallet = services.load_pallet(user=request.user, **serializer.validated_data)
        location = Location.objects.with_current_pallet().get(pk=pallet.location_id)
        return Response(
            LocationSerializer(location).data, status=status.HTTP_201_CREATED
        )


class MovementViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Load and unload log, newest first. `?kind=load|unload` narrows it."""

    serializer_class = MovementSerializer
    permission_classes = (CanViewDashboard,)

    def get_queryset(self):
        queryset = Movement.objects.select_related(
            "pallet", "location", "performed_by"
        ).order_by("-created_at", "-id")
        kind = self.request.query_params.get("kind", "").strip()
        if kind:
            if kind not in MovementKind.values:
                raise ValidationError(
                    {"kind": [f"Must be one of: {', '.join(MovementKind.values)}."]}
                )
            queryset = queryset.filter(kind=kind)
        return queryset


class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise Http404
        return Response(ShuttleSerializer(shuttle).data)


class DashboardView(APIView):
    permission_classes = (CanViewDashboard,)

    def get(self, request):
        return Response(build_dashboard())
