from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework.views import APIView

from common.dates import business_date
from common.exceptions import ClientException
from common.permissions import authorize_can_view_user_data, role_required
from common.response import success_response
from common.roles import Role
from users.models import User

from . import services
from .models import Attendance
from .serializers import CheckInOutSerializer


class CheckInView(APIView):
    # Field-worker action only - previously had no role check at all (any
    # authenticated role could POST a check-in), which was never intended.
    permission_classes = [role_required(Role.EMPLOYEE, Role.MANAGER)]

    def post(self, request):
        serializer = CheckInOutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.record_attendance(
            request.user, Attendance.Type.CHECK_IN, serializer.validated_data["lat"], serializer.validated_data["lng"]
        )
        return success_response("Checked in successfully.")


class CheckOutView(APIView):
    permission_classes = [role_required(Role.EMPLOYEE, Role.MANAGER)]

    def post(self, request):
        serializer = CheckInOutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.record_attendance(
            request.user, Attendance.Type.CHECK_OUT, serializer.validated_data["lat"], serializer.validated_data["lng"]
        )
        return success_response("Checked out successfully.")


class DailyAttendanceOverviewView(APIView):
    """Org-wide (Super Admin/Admin) or division-wide (Manager) attendance
    overview for one date - Employees don't have access (self-service only,
    see UserDailyAttendanceView with their own id)."""

    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)]

    def get(self, request):
        date_str = request.query_params.get("date")
        for_date = parse_date(date_str) if date_str else None
        if for_date is None:
            raise ClientException("`date` query parameter (YYYY-MM-DD) is required.")

        overview = services.get_daily_overview(for_date)

        if request.user.role == Role.MANAGER:
            division_employee_ids = set(
                User.objects.filter(
                    role=Role.EMPLOYEE, division_id=request.user.division_id, is_deleted=False
                ).values_list("id", flat=True)
            )
            overview = [row for row in overview if row["user_id"] in division_employee_ids]

        return success_response("Daily attendance overview retrieved successfully.", overview)


class UserDailyAttendanceView(APIView):
    def get(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id, is_deleted=False)
        authorize_can_view_user_data(request.user, target_user, action="view attendance")

        date_str = request.query_params.get("date")
        for_date = parse_date(date_str) if date_str else None
        if for_date is None:
            raise ClientException("`date` query parameter (YYYY-MM-DD) is required.")

        data = services.get_user_daily(target_user, for_date)
        data["total_hours"] = services.calculate_total_hours(data["blocks"])
        return success_response("User daily attendance retrieved successfully.", data)


class UserMonthlyAttendanceView(APIView):
    def get(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id, is_deleted=False)
        authorize_can_view_user_data(request.user, target_user, action="view attendance")

        month_str = request.query_params.get("month")  # "YYYY-MM"
        if not month_str:
            raise ClientException("`month` query parameter (YYYY-MM) is required.")
        try:
            year, month = (int(part) for part in month_str.split("-"))
        except ValueError:
            raise ClientException("`month` must be in YYYY-MM format.")

        data = services.get_user_monthly(target_user, year, month)
        return success_response("User monthly attendance retrieved successfully.", data)


class AttendanceRosterView(APIView):
    """Everyone the caller supervises for one date, absentees included.
    `date` defaults to today so a client needn't guess the server's date."""

    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)]

    def get(self, request):
        date_str = request.query_params.get("date")
        for_date = parse_date(date_str) if date_str else business_date()
        if for_date is None:
            raise ClientException("`date` must be in YYYY-MM-DD format.")

        return success_response(
            "Attendance roster retrieved successfully.",
            {"date": for_date, "rows": services.get_roster(request.user, for_date)},
        )
