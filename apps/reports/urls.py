from django.urls import path

from . import views

urlpatterns = [
    path("dashboard/overview", views.OpsOverviewView.as_view(), name="dashboard-overview"),
    path("dashboard/stats", views.DashboardStatsView.as_view(), name="dashboard-stats"),
    path("reports/ranking", views.RankingView.as_view(), name="ranking"),
]
