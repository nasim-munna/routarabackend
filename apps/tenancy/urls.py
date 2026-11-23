from django.urls import path

from . import views

urlpatterns = [
    path("auth/signup", views.SignupView.as_view(), name="signup"),
    path("company", views.CompanyView.as_view(), name="company"),
    path("company/setup-progress", views.SetupProgressView.as_view(), name="setup-progress"),
]
