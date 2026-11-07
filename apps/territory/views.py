from common.viewsets import SetupViewSet

from .models import Area, Region, Territory
from .serializers import AreaSerializer, RegionSerializer, TerritorySerializer


class RegionViewSet(SetupViewSet):
    queryset = Region.objects.all()
    serializer_class = RegionSerializer
    pagination_class = None


class AreaViewSet(SetupViewSet):
    queryset = Area.objects.select_related("region")
    serializer_class = AreaSerializer
    pagination_class = None
    filterset_fields = ["region"]


class TerritoryViewSet(SetupViewSet):
    queryset = Territory.objects.select_related("area__region", "division")
    serializer_class = TerritorySerializer
    pagination_class = None
    filterset_fields = ["area", "area__region", "division"]
    division_lookup = "division_id"
