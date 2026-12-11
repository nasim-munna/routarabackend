from django.urls import path

from . import views

urlpatterns = [
    path("notifications/devices", views.DeviceView.as_view(), name="notification-devices"),
]
