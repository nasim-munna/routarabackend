"""A copy of everything a company has, as a zip of CSV files, one per table.
Admins can download it any time, and especially before their data is deleted."""

import csv
import io
import tempfile
import zipfile

from tenancy.context import all_companies
from tenancy.purge import company_models

SECRET_COLUMNS = {"password", "token", "jti"}


def _text(value):
    if value is None:
        return ""
    return str(value)


def export_company(company):
    """A temporary file holding the zip. The caller sends and closes it."""
    out = tempfile.TemporaryFile()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive, all_companies():
        for model in sorted(company_models(), key=lambda m: m._meta.label):
            columns = [f.attname for f in model._meta.concrete_fields if f.attname not in SECRET_COLUMNS]
            rows = model._base_manager.filter(company=company).order_by("pk").values_list(*columns)
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(columns)
            count = 0
            for row in rows.iterator(chunk_size=2000):
                writer.writerow([_text(value) for value in row])
                count += 1
            if count:
                archive.writestr(f"{model._meta.app_label}/{model._meta.model_name}.csv", "﻿" + buffer.getvalue())
    out.seek(0)
    return out
