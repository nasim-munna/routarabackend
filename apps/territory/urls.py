from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter(trailing_slash=False)
router.register("regions", views.RegionViewSet)
router.register("areas", views.AreaViewSet)
router.register("territories", views.TerritoryViewSet)

urlpatterns = router.urls
