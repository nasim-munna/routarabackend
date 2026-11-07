from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from common.exceptions import ClientException
from common.permissions import authorize_can_view_user_data, role_required
from common.response import success_response
from common.roles import Role
from common.viewsets import STAFF_ROLES, SetupViewSet
from territory.models import Territory
from trade.serializers import OutletSerializer
from users.models import User
from users.selectors import visible_field_staff

from . import services
from .models import Beat, ItineraryDay, MonthlyTarget
from .serializers import BeatOutletsSerializer, BeatSerializer, ItinerarySerializer, TargetsSerializer


class BeatViewSet(SetupViewSet):
    queryset = Beat.objects.select_related("territory").annotate(outlet_count=Count("stops"))
    serializer_class = BeatSerializer
    write_roles = STAFF_ROLES
    filterset_fields = ["territory", "is_active"]
    search_fields = ["name", "code"]
    division_lookup = "territory__division_id"

    def _check_territory(self, serializer):
        territory = serializer.validated_data.get("territory")
        user = self.request.user
        if territory and user.role == Role.MANAGER and territory.division_id != user.division_id:
            raise ClientException("You can only manage beats in your division.")

    def perform_create(self, serializer):
        self._check_territory(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._check_territory(serializer)
        if "territory" in serializer.validated_data and serializer.validated_data["territory"] != serializer.instance.territory:
            if serializer.instance.stops.exists():
                raise ClientException("Remove this beat's outlets before moving it to another territory.")
        serializer.save()

    @action(detail=True, methods=["get", "put"], pagination_class=None, filter_backends=[])
    def outlets(self, request, pk=None):
        beat = self.get_object()

        if request.method == "PUT":
            serializer = BeatOutletsSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            services.set_beat_outlets(beat, serializer.validated_data["outlet_ids"])

        stops = beat.stops.select_related("outlet__channel", "outlet__territory", "outlet__distributor")
        return Response(OutletSerializer([stop.outlet for stop in stops], many=True).data)


def _employee_for(request, employee_id):
    employee = get_object_or_404(User, pk=employee_id, is_deleted=False)
    authorize_can_view_user_data(request.user, employee, action="plan work")
    return employee


class ItineraryView(APIView):
    permission_classes = [role_required(*STAFF_ROLES)]

    def _days(self, employee, first, last):
        days = ItineraryDay.objects.filter(employee=employee, date__range=(first, last)).select_related("beat")
        return [{"date": day.date, "beat": day.beat_id, "beat_name": day.beat.name} for day in days]

    def get(self, request):
        employee = _employee_for(request, request.query_params.get("employee") or 0)
        first, last = services.parse_month(request.query_params.get("month"))
        return success_response(data=self._days(employee, first, last))

    def put(self, request):
        serializer = ItinerarySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        employee = _employee_for(request, data["employee"])
        first, last = services.parse_month(data["month"])
        services.set_itinerary(employee, first, last, data["days"])
        return success_response("Itinerary saved.", self._days(employee, first, last))


class TargetsView(APIView):
    permission_classes = [role_required(*STAFF_ROLES)]

    def _rows(self, user, first):
        amounts = dict(MonthlyTarget.objects.filter(month=first).values_list("employee_id", "amount"))
        staff = visible_field_staff(user).filter(role=Role.EMPLOYEE).order_by("first_name", "last_name", "id")
        return [
            {
                "employee": person.id,
                "name": person.get_full_name(),
                "territory_name": person.territory.name if person.territory else None,
                "division_name": person.division.name if person.division else None,
                "amount": str(amounts.get(person.id, "0.00")),
            }
            for person in staff
        ]

    def get(self, request):
        first, _ = services.parse_month(request.query_params.get("month"))
        return success_response(data=self._rows(request.user, first))

    def put(self, request):
        serializer = TargetsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        first, _ = services.parse_month(data["month"])
        allowed = set(visible_field_staff(request.user).values_list("id", flat=True))
        if any(row["employee"] not in allowed for row in data["rows"]):
            raise ClientException("You can only set targets for people you supervise.")

        services.set_targets(first, data["rows"])
        return success_response("Targets saved.", self._rows(request.user, first))
