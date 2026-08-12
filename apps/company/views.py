from rest_framework import generics

from common.response import success_response

from .models import District, Division
from .serializers import DistrictSerializer, DivisionSerializer


class DivisionListView(generics.ListAPIView):
    """Reference data, small and rarely changes - unpaginated, but still
    wrapped in the standard {success, message, data} envelope like every
    other endpoint (overriding list() rather than just disabling
    pagination_class, which would otherwise return a bare JSON array)."""

    serializer_class = DivisionSerializer
    queryset = Division.objects.all()
    pagination_class = None

    def list(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_queryset(), many=True)
        return success_response("Divisions retrieved successfully.", serializer.data)


class DistrictListView(generics.ListAPIView):
    serializer_class = DistrictSerializer
    pagination_class = None

    def get_queryset(self):
        return District.objects.filter(division_id=self.kwargs["division_id"])

    def list(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_queryset(), many=True)
        return success_response("Districts retrieved successfully.", serializer.data)
