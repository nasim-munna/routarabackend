from django.urls import path

from . import views

urlpatterns = [
    path("address/division", views.DivisionListView.as_view(), name="division-list"),
    path("address/district/<int:division_id>", views.DistrictListView.as_view(), name="district-list"),
]
