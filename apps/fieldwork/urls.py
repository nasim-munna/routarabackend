from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter(trailing_slash=False)
router.register("non-productive-reasons", views.ReasonViewSet)
router.register("orders", views.OrderViewSet)
router.register("visits", views.VisitViewSet)

urlpatterns = [
    path("field-settings", views.FieldSettingsView.as_view(), name="field-settings"),
    path("field/bootstrap", views.BootstrapView.as_view(), name="field-bootstrap"),
    path("field/summary", views.SummaryView.as_view(), name="field-summary"),
    path("field/sync", views.SyncView.as_view(), name="field-sync"),
    path("field/visits/<uuid:client_id>/photo", views.VisitPhotoView.as_view(), name="field-visit-photo"),
    path("field/day-end", views.DayEndView.as_view(), name="field-day-end"),
    path("field/orders", views.MyOrdersView.as_view(), name="field-orders"),
    path("field/dues", views.TerritoryDuesView.as_view(), name="field-dues"),
    path("field/reports/skus", views.SkuReportView.as_view(), name="field-report-skus"),
    path("field/reports/outlets", views.OutletReportView.as_view(), name="field-report-outlets"),
    path("field/reports/kpi", views.KpiReportView.as_view(), name="field-report-kpi"),
    path("field/reports/timeline", views.TimelineView.as_view(), name="field-report-timeline"),
    *router.urls,
]
