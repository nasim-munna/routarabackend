from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.http import FileResponse, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from rest_framework import permissions, serializers
from rest_framework.views import APIView

from common import emails
from common.dates import business_date
from common.exceptions import ClientException
from common.permissions import role_required
from common.response import success_response
from common.roles import Role
from tenancy.context import all_companies, require_company_id
from tenancy.models import Company
from tenancy.owner import OwnerView, company_row

from . import services, sslcommerz
from .models import Cycle, Invoice, Method, PaymentAccount, PaymentSubmission, Plan
from .modules import MODULES, clean

ADMINS = (Role.SUPER_ADMIN, Role.ADMIN)


# ── What is sent ──────────────────────────────────────────────────────────


def plan_data(plan, owner=False):
    if plan is None:
        return None
    data = {
        "id": plan.id,
        "code": plan.code,
        "name": plan.name,
        "description": plan.description,
        "price_per_user": str(plan.price_per_user),
        "yearly_months": plan.yearly_months,
        "max_field_users": plan.max_field_users,
        "modules": clean(plan.modules),
        "is_public": plan.is_public,
        "is_active": plan.is_active,
    }
    if owner:
        data["sort_order"] = plan.sort_order
        data["companies"] = Company.objects.filter(plan=plan).count()
    return data


def account_data(account):
    return {
        "id": account.id,
        "method": account.method,
        "method_label": account.get_method_display(),
        "label": account.label,
        "details": account.details,
        "instructions": account.instructions,
        "is_active": account.is_active,
        "sort_order": account.sort_order,
    }


def submission_data(submission, owner=False):
    data = {
        "id": submission.id,
        "invoice_id": submission.invoice_id,
        "method": submission.method,
        "method_label": submission.get_method_display(),
        "account": submission.account.label if submission.account else None,
        "transaction_id": submission.transaction_id,
        "amount": f"{submission.amount:.2f}",
        "paid_on": submission.paid_on,
        "note": submission.payer_note,
        "status": submission.status,
        "review_note": submission.review_note,
        "reviewed_at": submission.reviewed_at,
        "created_at": submission.created_at,
    }
    if owner:
        company = submission.company
        data.update({
            "company": {"id": company.id, "name": company.name},
            "invoice": {"number": submission.invoice.number, "amount": f"{submission.invoice.amount:.2f}",
                        "description": submission.invoice.description, "status": submission.invoice.status},
            "submitted_by": submission.submitted_by.email if submission.submitted_by else None,
        })
    return data


def invoice_data(invoice, submissions=None):
    return {
        "id": invoice.id,
        "number": invoice.number,
        "kind": invoice.kind,
        "plan_name": invoice.plan_name,
        "cycle": invoice.cycle,
        "description": invoice.description,
        "period_start": invoice.period_start,
        "period_end": invoice.period_end,
        "field_users": invoice.field_users,
        "unit_price": f"{invoice.unit_price:.2f}",
        "amount": f"{invoice.amount:.2f}",
        "issued_on": invoice.issued_on,
        "due_on": invoice.due_on,
        "status": invoice.status,
        "paid_at": invoice.paid_at,
        "paid_via": invoice.get_paid_via_display() if invoice.paid_via else None,
        "payment_reference": invoice.payment_reference,
        "payments": [submission_data(s) for s in (submissions if submissions is not None else invoice.submissions.all())],
    }


def subscription_data(company):
    today = business_date()
    return {
        "status": company.status,
        "blocked_reason": company.blocked_reason(),
        "plan": plan_data(company.plan),
        "billing_cycle": company.billing_cycle,
        "paid_until": company.paid_until,
        "pending_plan": plan_data(company.pending_plan),
        "pending_cycle": company.pending_cycle or None,
        "cancel_at_period_end": company.cancel_at_period_end,
        "trial_ends_at": company.trial_ends_at,
        "trial_days_left": company.trial_days_left(),
        "field_users": company.field_user_count(),
        "user_limit": company.user_limit(),
        "own_price": str(company.price_per_field_user) if company.price_per_field_user is not None else None,
        "modules": company.modules(),
        "delete_data_on": company.delete_data_on,
        "days_until_deletion": (company.delete_data_on - today).days if company.delete_data_on else None,
        "data_deleted_at": company.data_deleted_at,
    }


def module_list():
    return [{"code": code, **info} for code, info in MODULES.items()]


# ── The company's side ────────────────────────────────────────────────────


def _company():
    return Company.objects.select_related("plan", "pending_plan").get(pk=require_company_id())


class BillingView(APIView):
    """The company's plan, the plans it can move to, where to pay, and its
    invoices. Open while the company is paused, so it can still pay."""

    permission_classes = [role_required(*ADMINS)]
    allowed_when_paused = True

    def get(self, request):
        company = _company()
        plans = Plan.objects.filter(is_active=True, is_public=True)
        if company.plan_id and not any(p.pk == company.plan_id for p in plans):
            plans = [*plans, company.plan]
        invoices = list(Invoice.objects.prefetch_related("submissions__account"))
        return success_response(
            "Billing retrieved successfully",
            {
                "subscription": subscription_data(company),
                "plans": [plan_data(plan) for plan in plans],
                "modules": module_list(),
                "accounts": [account_data(a) for a in PaymentAccount.objects.filter(is_active=True)],
                "methods": [{"value": value, "label": label} for value, label in Method.choices],
                "invoices": [invoice_data(invoice, list(invoice.submissions.all())) for invoice in invoices],
                "online_payment": sslcommerz.enabled(),
                "retention_days": settings.DATA_RETENTION_DAYS,
            },
        )


class ChoosePlanSerializer(serializers.Serializer):
    plan = serializers.IntegerField()
    cycle = serializers.ChoiceField(choices=Cycle.choices, default=Cycle.MONTHLY)


def choose(company, data, by_owner=False):
    """A new plan, or a change to the current one. Returns the invoice to pay,
    or None when the change waits for the next renewal."""
    plans = Plan.objects.all() if by_owner else Plan.objects.filter(is_active=True)
    plan = plans.filter(pk=data["plan"]).first()
    if plan is None:
        raise ClientException("Choose a plan.")
    today = business_date()
    if company.status == Company.Status.ACTIVE and company.paid_until and company.paid_until >= today:
        return services.change_plan(company, plan, data["cycle"], today)
    return services.subscribe(company, plan, data["cycle"], today, by_owner=by_owner)


class ChoosePlanView(APIView):
    permission_classes = [role_required(*ADMINS)]
    allowed_when_paused = True

    def post(self, request):
        serializer = ChoosePlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            company = Company.objects.select_for_update().get(pk=require_company_id())
            invoice = choose(company, serializer.validated_data)
        company = _company()
        if invoice is not None:
            message = "Invoice ready. Pay it to start the new plan."
        elif company.pending_plan_id or company.pending_cycle:
            message = f"Your plan changes on {company.paid_until + timedelta(days=1):%d %b %Y}."
        else:
            message = "Your plan is updated."
        return success_response(message, {
            "invoice": invoice_data(invoice, []) if invoice else None,
            "subscription": subscription_data(company),
        })


class CancelView(APIView):
    permission_classes = [role_required(Role.SUPER_ADMIN)]

    def post(self, request):
        with transaction.atomic():
            company = Company.objects.select_for_update().get(pk=require_company_id())
            services.cancel(company)
        return success_response(f"Your plan ends on {company.paid_until:%d %b %Y}.", subscription_data(_company()))

    def delete(self, request):
        with transaction.atomic():
            company = Company.objects.select_for_update().get(pk=require_company_id())
            services.resume(company)
        return success_response("Your plan will renew as usual.", subscription_data(_company()))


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


class SubmitPaymentSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Method.choices)
    account = serializers.IntegerField(required=False, allow_null=True)
    transaction_id = serializers.CharField(max_length=80)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=1)
    paid_on = serializers.DateField()
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")

    def validate_transaction_id(self, value):
        value = value.strip()
        if len(value) < 4:
            raise serializers.ValidationError("Enter the transaction ID from your payment.")
        return value

    def validate_paid_on(self, value):
        if value > business_date():
            raise serializers.ValidationError("The payment date can't be in the future.")
        return value


class SubmitPaymentView(APIView):
    """We paid: the transaction ID, for Metaboxsoft to check."""

    permission_classes = [role_required(*ADMINS)]
    allowed_when_paused = True

    def post(self, request, invoice_id):
        invoice = get_object_or_404(Invoice, pk=invoice_id)
        serializer = SubmitPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        account = None
        if data.get("account"):
            account = PaymentAccount.objects.filter(pk=data["account"], is_active=True).first()
        submission = services.submit_payment(
            invoice, request.user, method=data["method"], transaction_id=data["transaction_id"], amount=data["amount"],
            paid_on=data["paid_on"], account=account, note=data["note"],
        )
        return success_response(
            "Thank you. We'll check the payment and let you know, usually within a working day.",
            submission_data(submission), status=201,
        )


class ExportView(APIView):
    """Everything the company has, as a zip of CSV files."""

    permission_classes = [role_required(Role.SUPER_ADMIN)]
    allowed_when_paused = True

    def get(self, request):
        from .export import export_company

        company = _company()
        if company.data_deleted_at:
            raise ClientException("This company's data has already been deleted.")
        name = slugify(company.name) or "company"
        return FileResponse(export_company(company), as_attachment=True, filename=f"{name}-salestracker-{business_date()}.zip")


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


class PlanSerializer(serializers.ModelSerializer):
    modules = serializers.ListField(child=serializers.ChoiceField(choices=list(MODULES)), required=False)

    class Meta:
        model = Plan
        fields = ("code", "name", "description", "price_per_user", "yearly_months", "max_field_users", "modules",
                  "is_public", "is_active", "sort_order")
        extra_kwargs = {"code": {"required": False}}

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Give the plan a name.")
        return value

    def validate(self, attrs):
        if "modules" in attrs:
            attrs["modules"] = clean(attrs["modules"])
        if not self.instance and not attrs.get("code"):
            base = slugify(attrs.get("name", "")) or "plan"
            code, number = base, 2
            while Plan.objects.filter(code=code).exists():
                code, number = f"{base}-{number}", number + 1
            attrs["code"] = code
        return attrs


class OwnerPlansView(OwnerView):
    def get(self, request):
        return success_response("Plans retrieved successfully", {
            "plans": [plan_data(plan, owner=True) for plan in Plan.objects.all()],
            "modules": module_list(),
        })

    def post(self, request):
        serializer = PlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan = serializer.save()
        return success_response("Plan created", plan_data(plan, owner=True), status=201)


class OwnerPlanView(OwnerView):
    def patch(self, request, plan_id):
        plan = get_object_or_404(Plan, pk=plan_id)
        serializer = PlanSerializer(plan, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        plan = serializer.save()
        return success_response("Plan saved. New prices apply from each company's next invoice.", plan_data(plan, owner=True))

    def delete(self, request, plan_id):
        plan = get_object_or_404(Plan, pk=plan_id)
        used = (
            Company.objects.filter(plan=plan).exists()
            or Company.objects.filter(pending_plan=plan).exists()
            or Invoice.all_companies.filter(plan=plan).exists()
        )
        if used:
            plan.is_active = False
            plan.save(update_fields=["is_active", "updated_at"])
            return success_response("This plan has been used, so it's turned off instead of deleted.", plan_data(plan, owner=True))
        plan.delete()
        return success_response("Plan deleted")


class AccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentAccount
        fields = ("method", "label", "details", "instructions", "is_active", "sort_order")


class OwnerAccountsView(OwnerView):
    def get(self, request):
        return success_response("Payment accounts retrieved successfully",
                                [account_data(a) for a in PaymentAccount.objects.all()])

    def post(self, request):
        serializer = AccountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return success_response("Payment account added", account_data(serializer.save()), status=201)


class OwnerAccountView(OwnerView):
    def patch(self, request, account_id):
        account = get_object_or_404(PaymentAccount, pk=account_id)
        serializer = AccountSerializer(account, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return success_response("Payment account saved", account_data(serializer.save()))

    def delete(self, request, account_id):
        get_object_or_404(PaymentAccount, pk=account_id).delete()
        return success_response("Payment account removed")


class OwnerPaymentsView(OwnerView):
    """Payments customers say they made. Waiting ones first."""

    def get(self, request):
        with all_companies():
            submissions = PaymentSubmission.all_companies.select_related("company", "invoice", "account", "submitted_by")
            status = request.query_params.get("status")
            if status:
                submissions = submissions.filter(status=status)
            rows = [submission_data(s, owner=True) for s in submissions[:200]]
        return success_response("Payments retrieved successfully", rows)


class OwnerReviewPaymentView(OwnerView):
    def post(self, request, submission_id, decision):
        if decision not in ("approve", "reject"):
            raise ClientException("Unknown action.")
        submission = get_object_or_404(PaymentSubmission.all_companies.select_related("company", "invoice"), pk=submission_id)
        note = str(request.data.get("note") or "").strip()
        if decision == "approve":
            submission = services.approve_payment(submission, request.user, note)
            self.record(submission.company, "PAYMENT_APPROVED",
                        f"{submission.invoice.number}, {submission.get_method_display()} {submission.transaction_id}")
            message = "Payment approved and the invoice is paid"
        else:
            submission = services.reject_payment(submission, request.user, note)
            self.record(submission.company, "PAYMENT_REJECTED", f"{submission.invoice.number}: {note}")
            message = "Payment rejected and the customer told why"
        with all_companies():
            submission = PaymentSubmission.all_companies.select_related("company", "invoice", "account", "submitted_by").get(pk=submission.pk)
            return success_response(message, submission_data(submission, owner=True))


class OwnerCompanyInvoicesView(OwnerView):
    def get(self, request, company_id):
        company = self.company(company_id)
        with all_companies():
            invoices = list(Invoice.all_companies.filter(company=company).prefetch_related("submissions__account"))
            rows = [invoice_data(invoice, list(invoice.submissions.all())) for invoice in invoices]
        return success_response("Invoices retrieved successfully", rows)


class OwnerCompanyPlanSerializer(ChoosePlanSerializer):
    mark_paid = serializers.BooleanField(default=False)
    reference = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class OwnerCompanyPlanView(OwnerView):
    """The owner puts a company on a plan: an invoice for it, and optionally
    marked as paid at once (for a payment received some other way)."""

    def post(self, request, company_id):
        serializer = OwnerCompanyPlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            company = Company.objects.select_for_update().get(pk=self.company(company_id).pk)
            invoice = choose(company, data, by_owner=True)
            if invoice is not None and data["mark_paid"]:
                invoice = services.mark_paid(invoice, Invoice.Via.MANUAL, data["reference"])
        company.refresh_from_db()
        plan = Plan.objects.get(pk=data["plan"])
        detail = f"{plan.name}, {data['cycle'].lower()}"
        if invoice is not None:
            detail += f", {invoice.number}{' paid' if data['mark_paid'] else ''}"
        self.record(company, "PLAN", detail)
        return success_response("Plan set", company_row(company))


class OwnerMarkPaidView(OwnerView):
    """Records a payment made outside the website, such as cash."""

    def post(self, request, invoice_id):
        invoice = get_object_or_404(Invoice.all_companies, pk=invoice_id)
        if invoice.status != Invoice.Status.UNPAID:
            raise ClientException("Only unpaid invoices can be marked as paid.")
        reference = str(request.data.get("reference") or "").strip()
        invoice = services.mark_paid(invoice, Invoice.Via.MANUAL, reference)
        self.record(invoice.company, "INVOICE_PAID", f"{invoice.number}{f', {reference}' if reference else ''}")
        with all_companies():
            return success_response("Invoice marked as paid", invoice_data(invoice))


class OwnerVoidView(OwnerView):
    def post(self, request, invoice_id):
        invoice = get_object_or_404(Invoice.all_companies, pk=invoice_id)
        if invoice.status != Invoice.Status.UNPAID:
            raise ClientException("Only unpaid invoices can be cancelled.")
        invoice.status = Invoice.Status.VOID
        invoice.save(update_fields=["status"])
        self.record(invoice.company, "INVOICE_CANCELLED", invoice.number)
        with all_companies():
            return success_response("Invoice cancelled", invoice_data(invoice))


class OwnerCompanyDataView(OwnerView):
    """Keeping a stopped company's data longer, or deleting it now."""

    def post(self, request, company_id):
        from tenancy.purge import purge_company

        company = self.company(company_id)
        action = request.data.get("action")
        if action == "keep":
            try:
                days = int(request.data.get("days"))
            except (TypeError, ValueError):
                raise ClientException("Choose how many days.")
            if not 1 <= days <= 365:
                raise ClientException("Keep it 1 to 365 days longer.")
            if company.delete_data_on is None:
                raise ClientException("This company's data isn't due to be deleted.")
            company.delete_data_on = max(company.delete_data_on, business_date()) + timedelta(days=days)
            company.deletion_notices_sent = 0
            company.save(update_fields=["delete_data_on", "deletion_notices_sent", "updated_at"])
            self.record(company, "DATA_KEPT", f"until {company.delete_data_on:%d %b %Y}")
            return success_response(f"Data kept until {company.delete_data_on:%d %b %Y}", company_row(company))
        if action == "delete":
            if company.blocked_reason() is None:
                raise ClientException("Stop the company first. A working company's data is never deleted.")
            if str(request.data.get("confirm") or "").strip() != company.name:
                raise ClientException("Type the company's name to confirm.")
            purge_company(company, reason="Deleted by the owner", by=request.user)
            company.refresh_from_db()
            return success_response("The company's data has been deleted", company_row(company))
        raise ClientException("Unknown action.")
