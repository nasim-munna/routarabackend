from django.urls import path

from . import views

urlpatterns = [
    path("billing", views.BillingView.as_view(), name="billing"),
    path("billing/plan", views.ChoosePlanView.as_view(), name="billing-plan"),
    path("billing/cancel", views.CancelView.as_view(), name="billing-cancel"),
    path("billing/export", views.ExportView.as_view(), name="billing-export"),
    path("billing/invoices/<int:invoice_id>", views.InvoiceView.as_view(), name="invoice"),
    path("billing/invoices/<int:invoice_id>/payments", views.SubmitPaymentView.as_view(), name="invoice-payments"),
    path("billing/invoices/<int:invoice_id>/pay", views.PayInvoiceView.as_view(), name="invoice-pay"),
    path("billing/sslcommerz/return/<str:result>", views.SslcommerzReturnView.as_view(), name="sslcommerz-return"),
    path("billing/sslcommerz/ipn", views.SslcommerzIpnView.as_view(), name="sslcommerz-ipn"),
    # The platform owner's console
    path("owner/plans", views.OwnerPlansView.as_view(), name="owner-plans"),
    path("owner/plans/<int:plan_id>", views.OwnerPlanView.as_view(), name="owner-plan"),
    path("owner/payment-accounts", views.OwnerAccountsView.as_view(), name="owner-accounts"),
    path("owner/payment-accounts/<int:account_id>", views.OwnerAccountView.as_view(), name="owner-account"),
    path("owner/payments", views.OwnerPaymentsView.as_view(), name="owner-payments"),
    path("owner/payments/<int:submission_id>/<str:decision>", views.OwnerReviewPaymentView.as_view(), name="owner-payment-review"),
    path("owner/companies/<int:company_id>/invoices", views.OwnerCompanyInvoicesView.as_view(), name="owner-invoices"),
    path("owner/companies/<int:company_id>/plan", views.OwnerCompanyPlanView.as_view(), name="owner-company-plan"),
    path("owner/companies/<int:company_id>/data", views.OwnerCompanyDataView.as_view(), name="owner-company-data"),
    path("owner/invoices/<int:invoice_id>/mark-paid", views.OwnerMarkPaidView.as_view(), name="owner-mark-paid"),
    path("owner/invoices/<int:invoice_id>/void", views.OwnerVoidView.as_view(), name="owner-void"),
]
