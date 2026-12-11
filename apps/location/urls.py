from django.urls import path

from . import views

urlpatterns = [
    path("location/live", views.LivePositionsView.as_view(), name="location-live"),
    path("location/gps-alerts", views.GpsAlertListView.as_view(), name="location-gps-alerts"),
    path("location/snapshots/<int:user_id>", views.LocationSnapshotListView.as_view(), name="location-snapshots"),
]
