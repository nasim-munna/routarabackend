from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter(trailing_slash=False)
router.register("indents", views.IndentViewSet)
router.register("primary-invoices", views.PrimaryInvoiceViewSet)
router.register("deposits", views.DepositViewSet)
router.register("deliveries/pending", views.PendingOrdersViewSet, basename="pending-orders")
router.register("deliveries", views.DeliveryViewSet)
router.register("damage-claims", views.DamageClaimViewSet)
router.register("stock/movements", views.MovementViewSet)

urlpatterns = [
    path("stock", views.StockView.as_view(), name="stock"),
    path("stock/daily", views.DailyStockView.as_view(), name="stock-daily"),
    path("stock/adjust", views.StockAdjustView.as_view(), name="stock-adjust"),
    path("distribution/balance", views.BalanceView.as_view(), name="distribution-balance"),
    path("outlet-dues", views.OutletDuesView.as_view(), name="outlet-dues"),
    path("outlet-payments", views.OutletPaymentView.as_view(), name="outlet-payments"),
    path("reports/order-vs-delivery", views.OrderVsDeliveryView.as_view(), name="order-vs-delivery"),
    path("reports/sales", views.SalesReportView.as_view(), name="sales-report"),
    path("reports/stock-summary", views.StockSummaryView.as_view(), name="stock-summary"),
    path("reports/money-summary", views.MoneySummaryView.as_view(), name="money-summary"),
    *router.urls,
]
