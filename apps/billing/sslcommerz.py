"""Paying invoices online through SSLCommerz (cards, bKash, Nagad, banks).

1. `start` opens a payment session and returns SSLCommerz's payment page.
2. The person pays there. SSLCommerz then sends their browser back to us, and
   also calls us directly (the IPN), each time with a `val_id`.
3. `confirm` never trusts what was posted: it asks SSLCommerz's validation API
   about the `val_id`, and only marks the invoice paid if SSLCommerz says the
   payment is valid for exactly this transaction, amount and currency.

Without SSLCOMMERZ_STORE_ID and SSLCOMMERZ_STORE_PASSWORD this is switched off.
"""

import json
import logging
import uuid
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import transaction

from common import emails
from common.exceptions import ClientException
from tenancy.context import all_companies

from .models import Invoice, Payment

logger = logging.getLogger(__name__)
VALID = ("VALID", "VALIDATED")


def enabled():
    return bool(settings.SSLCOMMERZ_STORE_ID and settings.SSLCOMMERZ_STORE_PASSWORD)


def _host():
    return "https://sandbox.sslcommerz.com" if settings.SSLCOMMERZ_SANDBOX else "https://securepay.sslcommerz.com"


def _post(url, fields):
    request = Request(url, data=urlencode(fields).encode(), method="POST")
    with urlopen(request, timeout=30) as response:  # nosec B310 - always an https:// SSLCommerz address
        return json.loads(response.read().decode())


def _get(url):
    with urlopen(url, timeout=30) as response:  # nosec B310 - always an https:// SSLCommerz address
        return json.loads(response.read().decode())


def start(invoice, user):
    """Opens a payment for `invoice` and returns the page to send the person to."""
    if not enabled():
        raise ClientException("Online payment isn't set up yet. Please pay by bank transfer and tell Metaboxsoft.")
    if invoice.status != Invoice.Status.UNPAID:
        raise ClientException("This invoice doesn't need paying.")

    payment = Payment.objects.create(invoice=invoice, tran_id=uuid.uuid4().hex[:30], amount=invoice.amount)
    back = emails.panel_link("/api/v1/billing/sslcommerz")
    fields = {
        "store_id": settings.SSLCOMMERZ_STORE_ID,
        "store_passwd": settings.SSLCOMMERZ_STORE_PASSWORD,
        "total_amount": f"{invoice.amount:.2f}",
        "currency": "BDT",
        "tran_id": payment.tran_id,
        "success_url": f"{back}/return/success",
        "fail_url": f"{back}/return/failed",
        "cancel_url": f"{back}/return/cancelled",
        "ipn_url": f"{back}/ipn",
        "cus_name": user.get_full_name(),
        "cus_email": user.email,
        "cus_phone": user.phone or invoice.company.phone or "01700000000",
        "cus_add1": invoice.company.name,
        "cus_city": "Dhaka",
        "cus_postcode": "1000",
        "cus_country": "Bangladesh",
        "shipping_method": "NO",
        "num_of_item": 1,
        "product_name": f"Metaboxsoft SalesTracker {invoice.number}",
        "product_category": "Software subscription",
        "product_profile": "non-physical-goods",
    }
    try:
        reply = _post(f"{_host()}/gwprocess/v4/api.php", fields)
    except Exception:
        logger.exception("SSLCommerz session for %s failed", payment.tran_id)
        reply = {}
    payment.gateway_reply = {"session": {key: reply.get(key) for key in ("status", "failedreason", "sessionkey")}}
    if reply.get("status") != "SUCCESS" or not reply.get("GatewayPageURL"):
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status", "gateway_reply", "updated_at"])
        raise ClientException("The payment page couldn't be opened. Please try again in a few minutes.")
    payment.save(update_fields=["gateway_reply", "updated_at"])
    return reply["GatewayPageURL"]


def confirm(posted):
    """Checks a payment SSLCommerz told us about, and records it if valid.
    Safe to call more than once for the same payment. Returns the Payment, or
    None if the post doesn't match any payment."""
    from .services import mark_paid

    tran_id, val_id = str(posted.get("tran_id") or ""), str(posted.get("val_id") or "")
    with all_companies():
        payment = Payment.all_companies.select_related("invoice").filter(tran_id=tran_id).first()
    if payment is None:
        return None
    if payment.status == Payment.Status.PAID or not val_id:
        return payment

    try:
        reply = _get(
            f"{_host()}/validator/api/validationserverAPI.php?"
            + urlencode({"val_id": val_id, "store_id": settings.SSLCOMMERZ_STORE_ID,
                         "store_passwd": settings.SSLCOMMERZ_STORE_PASSWORD, "format": "json"})
        )
    except Exception:
        logger.exception("SSLCommerz validation for %s failed", tran_id)
        return payment

    try:
        amount_matches = Decimal(str(reply.get("amount"))) == payment.amount
    except InvalidOperation:
        amount_matches = False
    valid = reply.get("status") in VALID and reply.get("tran_id") == payment.tran_id and amount_matches and reply.get("currency") == "BDT"

    with transaction.atomic(), all_companies():
        payment = Payment.all_companies.select_for_update().get(pk=payment.pk)
        if payment.status == Payment.Status.PAID:
            return payment
        payment.gateway_reply = {
            **payment.gateway_reply,
            "validation": {key: reply.get(key) for key in ("status", "tran_id", "amount", "currency", "bank_tran_id", "card_type")},
        }
        payment.val_id = val_id[:80]
        payment.status = Payment.Status.PAID if valid else Payment.Status.FAILED
        payment.save(update_fields=["gateway_reply", "val_id", "status", "updated_at"])
    if valid:
        mark_paid(payment.invoice, Invoice.Via.SSLCOMMERZ, reply.get("bank_tran_id") or val_id)
    else:
        logger.warning("SSLCommerz said payment %s isn't valid: %s", tran_id, reply.get("status"))
    return payment
