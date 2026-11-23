from django.urls import path
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from . import views

urlpatterns = [
    # Auth
    path("auth/login", views.LoginView.as_view(), name="login"),
    path("auth/token/refresh", TokenRefreshView.as_view(), name="token-refresh"),
    path("auth/logout", TokenBlacklistView.as_view(), name="logout"),
    path("auth/companies", views.CompaniesView.as_view(), name="companies"),
    path("auth/password/forgot", views.ForgotPasswordView.as_view(), name="forgot-password"),
    path("auth/password/reset", views.ResetPasswordView.as_view(), name="reset-password"),
    path("auth/switch", views.SwitchCompanyView.as_view(), name="switch-company"),

    # User management
    path("user/create/admin", views.CreateAdminView.as_view(), name="create-admin"),
    path("user/create/manager", views.CreateManagerView.as_view(), name="create-manager"),
    path("user/create/employee", views.CreateEmployeeView.as_view(), name="create-employee"),
    path("user/create/operator", views.CreateOperatorView.as_view(), name="create-operator"),
    path("user/account/complete", views.CompleteAccountView.as_view(), name="complete-account"),
    path("user/me", views.MeView.as_view(), name="me"),
    path("user/others", views.OthersListView.as_view(), name="others"),
    path("user/<int:user_id>", views.PersonDetailView.as_view(), name="person-detail"),
    path("user/update/personal-info/<int:user_id>", views.UpdatePersonalInfoView.as_view(), name="update-personal-info"),
    path("user/update/password/<int:user_id>", views.UpdatePasswordView.as_view(), name="update-password"),
    path("user/delete/<int:user_id>", views.DeleteUserView.as_view(), name="delete-user"),
]
