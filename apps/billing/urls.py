from django.urls import path

from . import views

urlpatterns = [
    path("billing", views.BillingView.as_view(), name="billing"),
    path("billing/invoices/<int:invoice_id>", views.InvoiceView.as_view(), name="invoice"),
    path("billing/invoices/<int:invoice_id>/pay", views.PayInvoiceView.as_view(), name="invoice-pay"),
    path("billing/sslcommerz/return/<str:result>", views.SslcommerzReturnView.as_view(), name="sslcommerz-return"),
    path("billing/sslcommerz/ipn", views.SslcommerzIpnView.as_view(), name="sslcommerz-ipn"),
    path("owner/companies/<int:company_id>/invoices", views.OwnerCompanyInvoicesView.as_view(), name="owner-invoices"),
    path("owner/invoices/<int:invoice_id>/mark-paid", views.OwnerMarkPaidView.as_view(), name="owner-mark-paid"),
    path("owner/invoices/<int:invoice_id>/void", views.OwnerVoidView.as_view(), name="owner-void"),
]
