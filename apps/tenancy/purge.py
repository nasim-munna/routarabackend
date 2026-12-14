"""Deleting everything a company has, for good.

Runs when a stopped company's retention period ends (see billing.services).
Every row that belongs to the company goes: people, outlets, orders, visits,
attendance, locations, messages, photos on disk. What stays is the company's
name and its invoices and payments, because Metaboxsoft's own accounts need
them, plus the owner's record of what was done.
"""

import logging

from django.apps import apps
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import ProtectedError, RestrictedError
from django.utils import timezone

from .context import all_companies
from .models import Company, OwnerAction

logger = logging.getLogger(__name__)

# Kept: Metaboxsoft's own books.
KEEP = {"billing.invoice", "billing.payment", "billing.paymentsubmission"}


def company_models():
    """Every table with a `company` link to Company, except the kept ones."""
    found = []
    for model in apps.get_models():
        if model._meta.label_lower in KEEP or model is Company:
            continue
        field = next((f for f in model._meta.concrete_fields if f.name == "company"), None)
        if field is not None and field.is_relation and field.related_model is Company:
            found.append(model)
    return found


def _delete_folder(path):
    try:
        folders, files = default_storage.listdir(path)
    except (FileNotFoundError, NotImplementedError, OSError):
        return 0
    removed = 0
    for name in files:
        default_storage.delete(f"{path}/{name}")
        removed += 1
    for name in folders:
        removed += _delete_folder(f"{path}/{name}")
    return removed


FILE_FOLDERS = ("visits/{id}",)


def purge_company(company, reason="", by=None):
    """Deletes the company's data. Tables are emptied in whatever order their
    links allow: a table still pointed at by another is retried after the
    other is empty. Returns how many rows each table lost."""
    counts = {}
    with transaction.atomic(), all_companies():
        remaining = company_models()
        while remaining:
            progress, blocked = False, []
            for model in remaining:
                try:
                    with transaction.atomic():
                        _, per_model = model._base_manager.filter(company=company).delete()
                except (ProtectedError, RestrictedError):
                    blocked.append(model)
                    continue
                progress = True
                for label, number in per_model.items():
                    counts[label] = counts.get(label, 0) + number
            if blocked and not progress:
                names = ", ".join(model._meta.label for model in blocked)
                raise RuntimeError(f"Could not delete {company}'s data; still linked: {names}")
            remaining = blocked

        company.status = Company.Status.CANCELLED
        company.delete_data_on = None
        company.data_deleted_at = timezone.now()
        company.pending_plan = None
        company.save(update_fields=["status", "delete_data_on", "data_deleted_at", "pending_plan", "updated_at"])
        if by is not None:
            OwnerAction.objects.create(owner=by, company=company, action="DATA_DELETED", detail=reason[:300])

        def remove_files():
            files = sum(_delete_folder(folder.format(id=company.pk)) for folder in FILE_FOLDERS)
            logger.info("Deleted %s files of company %s", files, company.pk)

        transaction.on_commit(remove_files)

    logger.warning("Deleted the data of company %s (%s): %s. %s", company.pk, company.name, sum(counts.values()), reason)
    return company
