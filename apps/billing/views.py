from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from rest_framework import permissions
from rest_framework.views import APIView

from common import emails
from common.exceptions import ClientException
from common.permissions import role_required
from common.response import success_response
from common.roles import Role
from tenancy.context import require_company_id
from tenancy.models import Company
from tenancy.owner import OwnerView

from . import sslcommerz
from .models import Invoice
from .services import mark_paid

ADMINS = (Role.SUPER_ADMIN, Role.ADMIN)


def invoice_data(invoice):
    return {
        "id": invoice.id,
        "number": invoice.number,
        "period_start": invoice.period_start,
        "period_end": invoice.period_end,
        "field_users": invoice.field_users,
        "unit_price": str(invoice.unit_price),
        "amount": str(invoice.amount),
        "issued_on": invoice.issued_on,
        "due_on": invoice.due_on,
        "status": invoice.status,
        "paid_at": invoice.paid_at,
        "paid_via": invoice.get_paid_via_display() if invoice.paid_via else None,
        "payment_reference": invoice.payment_reference,
    }


class BillingView(APIView):
    """The company's plan, price and invoices. Open while the company is
    paused, so an overdue invoice can still be paid."""

    permission_classes = [role_required(*ADMINS)]
    allowed_when_paused = True

    def get(self, request):
        company = Company.objects.get(pk=require_company_id())
        return success_response(
            "Billing retrieved successfully",
            {
                "plan": company.plan,
                "status": company.status,
                "price_per_field_user": str(company.monthly_price()),
                "field_users": company.field_user_count(),
                "field_user_limit": company.field_user_limit,
                "next_invoice_on": company.next_invoice_on,
                "online_payment": sslcommerz.enabled(),
                "invoices": [invoice_data(invoice) for invoice in Invoice.objects.all()],
            },
        )


class InvoiceView(APIView):
    """One invoice, with what's needed to print it."""

    permission_classes = [role_required(*ADMINS)]
    allowed_when_paused = True

    def get(self, request, invoice_id):
        invoice = get_object_or_404(Invoice, pk=invoice_id)
        company = Company.objects.get(pk=invoice.company_id)
        return success_response(
            "Invoice retrieved successfully",
            {
                **invoice_data(invoice),
                "company": {"name": company.name, "phone": company.phone},
                "seller": settings.BILLING_SELLER,
            },
        )


class PayInvoiceView(APIView):
    permission_classes = [role_required(*ADMINS)]
    allowed_when_paused = True

    def post(self, request, invoice_id):
        invoice = get_object_or_404(Invoice.objects.select_related("company"), pk=invoice_id)
        return success_response("Opening the payment page", {"url": sslcommerz.start(invoice, request.user)})


class SslcommerzReturnView(APIView):
    """Where SSLCommerz sends the person's browser after paying, failing or
    cancelling. The payment is checked with SSLCommerz, then the person lands
    back on the Billing page."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request, result):
        outcome = result if result in ("success", "failed", "cancelled") else "failed"
        if outcome == "success":
            payment = sslcommerz.confirm(request.POST)
            if payment is None or payment.status != payment.Status.PAID:
                outcome = "pending"
        return HttpResponseRedirect(emails.panel_link(f"/billing?payment={outcome}"))


class SslcommerzIpnView(APIView):
    """SSLCommerz's own server-to-server notice of a payment."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        sslcommerz.confirm(request.POST)
        return HttpResponse("OK")


# ── The owner's side ──────────────────────────────────────────────────────


class OwnerCompanyInvoicesView(OwnerView):
    def get(self, request, company_id):
        company = self.company(company_id)
        invoices = Invoice.all_companies.filter(company=company)
        return success_response("Invoices retrieved successfully", [invoice_data(invoice) for invoice in invoices])


class OwnerMarkPaidView(OwnerView):
    """Records a payment made outside the website, such as a bank transfer."""

    def post(self, request, invoice_id):
        invoice = get_object_or_404(Invoice.all_companies, pk=invoice_id)
        if invoice.status != Invoice.Status.UNPAID:
            raise ClientException("Only unpaid invoices can be marked as paid.")
        reference = str(request.data.get("reference") or "").strip()
        invoice = mark_paid(invoice, Invoice.Via.MANUAL, reference)
        self.record(invoice.company, "INVOICE_PAID", f"{invoice.number}{f', {reference}' if reference else ''}")
        return success_response("Invoice marked as paid", invoice_data(invoice))


class OwnerVoidView(OwnerView):
    def post(self, request, invoice_id):
        invoice = get_object_or_404(Invoice.all_companies, pk=invoice_id)
        if invoice.status != Invoice.Status.UNPAID:
            raise ClientException("Only unpaid invoices can be cancelled.")
        invoice.status = Invoice.Status.VOID
        invoice.save(update_fields=["status"])
        self.record(invoice.company, "INVOICE_CANCELLED", invoice.number)
        return success_response("Invoice cancelled", invoice_data(invoice))
