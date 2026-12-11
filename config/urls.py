from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("api/v1/", include("users.urls")),
    path("api/v1/", include("tenancy.urls")),
    path("api/v1/", include("company.urls")),
    path("api/v1/", include("location.urls")),
    path("api/v1/", include("attendance.urls")),
    path("api/v1/", include("conversation.urls")),
    path("api/v1/", include("reports.urls")),
    path("api/v1/", include("territory.urls")),
    path("api/v1/", include("trade.urls")),
    path("api/v1/", include("catalog.urls")),
    path("api/v1/", include("planning.urls")),
    path("api/v1/", include("fieldwork.urls")),
    path("api/v1/", include("distribution.urls")),
    path("api/v1/", include("leave.urls")),
    path("api/v1/", include("expenses.urls")),
    path("api/v1/", include("billing.urls")),
    path("api/v1/", include("notification.urls")),

    # API docs (replaces the old springdoc-openapi Swagger UI)
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

# Django's own admin site is a second way in with full access to every company,
# so it stays off unless DJANGO_ADMIN_ENABLED is set (or while developing).
if settings.DJANGO_ADMIN_ENABLED or settings.DEBUG:
    urlpatterns.append(path("admin/", admin.site.urls))

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
