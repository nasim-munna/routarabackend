from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter(trailing_slash=False)
router.register("product-categories", views.CategoryViewSet)
router.register("products", views.ProductViewSet)

urlpatterns = router.urls
