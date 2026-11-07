from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter(trailing_slash=False)
router.register("distributors", views.DistributorViewSet)
router.register("outlet-channels", views.OutletChannelViewSet)
router.register("outlets", views.OutletViewSet)

urlpatterns = router.urls
