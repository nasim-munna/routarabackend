from django.urls import path

from . import views

urlpatterns = [
    path("location/snapshots/<int:user_id>", views.LocationSnapshotListView.as_view(), name="location-snapshots"),
]
