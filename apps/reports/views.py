from rest_framework.views import APIView

from common.exceptions import ClientException
from common.permissions import role_required
from common.response import success_response
from common.roles import Role

from . import ranking, services


class DashboardStatsView(APIView):
    """Single endpoint, response shape depends on the caller's role - the
    Kotlin app's home-screen dashboard (already built for the 3-role system)
    will need a small update to consume the Manager/Employee shapes too as
    part of the app-repointing work in Phase 10."""

    def get(self, request):
        user = request.user

        if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
            data = services.get_admin_dashboard_stats()
        elif user.role == Role.MANAGER:
            data = services.get_manager_dashboard_stats(user)
        else:
            data = services.get_employee_dashboard_stats(user)

        return success_response("Dashboard stats retrieved successfully.", data)


class OpsOverviewView(APIView):
    """Admin-panel dashboard, scoped to the people the caller supervises."""

    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)]

    def get(self, request):
        return success_response("Overview retrieved successfully.", services.get_ops_overview(request.user))


class RankingView(APIView):
    """Salesperson ranking for a period. Admins see every rep, managers their
    division, and reps the top of their division plus their own place."""

    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER, Role.EMPLOYEE)]

    def get(self, request):
        params = request.query_params
        division = params.get("division")
        if division and not division.isdigit():
            raise ClientException("`division` must be a division id.")
        data = ranking.leaderboard(
            request.user,
            period=params.get("period") or "month",
            measure=params.get("by") or "sales",
            first=ranking.parse_day(params.get("from")),
            last=ranking.parse_day(params.get("to")),
            division_id=int(division) if division else None,
        )
        return success_response("Ranking retrieved successfully", data)
