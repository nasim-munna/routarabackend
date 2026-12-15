from django.urls import path

from .setup_checklist import SetupChecklistView
from . import owner, views

urlpatterns = [
    path("auth/signup", views.SignupView.as_view(), name="signup"),
    path("auth/signup/code", views.SignupCodeView.as_view(), name="signup-code"),
    path("support-contacts", views.SupportContactsView.as_view(), name="support-contacts"),
    path("owner/support-contacts", owner.OwnerSupportContactsView.as_view(), name="owner-support-contacts"),
    path("owner/support-contacts/<int:contact_id>", owner.OwnerSupportContactView.as_view(), name="owner-support-contact"),
    path("company", views.CompanyView.as_view(), name="company"),
    path("company/setup-progress", SetupChecklistView.as_view(), name="setup-progress"),
    # The platform owner's console
    path("owner/companies", owner.CompanyListView.as_view(), name="owner-companies"),
    path("owner/companies/<int:company_id>", owner.CompanyDetailView.as_view(), name="owner-company"),
    path("owner/companies/<int:company_id>/extend-trial", owner.ExtendTrialView.as_view(), name="owner-extend-trial"),
    path("owner/companies/<int:company_id>/activate", owner.ActivateView.as_view(), name="owner-activate"),
    path("owner/companies/<int:company_id>/suspend", owner.SuspendView.as_view(), name="owner-suspend"),
    path("owner/companies/<int:company_id>/support-sign-in", owner.SupportSignInView.as_view(), name="owner-support"),
]
