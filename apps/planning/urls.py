from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter(trailing_slash=False)
router.register("beats", views.BeatViewSet)

urlpatterns = [
    path("itinerary", views.ItineraryView.as_view(), name="itinerary"),
    path("targets", views.TargetsView.as_view(), name="targets"),
    *router.urls,
]
