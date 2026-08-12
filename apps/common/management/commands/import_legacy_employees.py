"""
One-time import: pulls real employee accounts from the OLD legacy Spring
Boot app's own database (tracking_database - a separate, still-live
database on the same VPS, not the one this app uses) into this app's
users_user table, so existing employees can log in here with their
existing email/password.

Deliberately NOT a repurposing of migrate_legacy_data.py: that command
assumes the legacy tables live in this app's own database (they don't -
they're in a separate "legacy" DB connection, see settings.DATABASES) and
preserves original row IDs (which collide with accounts already created in
this app). This command assigns fresh IDs instead, since only user
accounts are being imported here - not the legacy attendance/location/chat
history, which would need matching IDs to stay linked to their users.

Role mapping shifts every legacy role down one tier, to leave room for this
app's own Super Admin at the top:
    legacy EMPLOYEE    -> EMPLOYEE
    legacy ADMIN       -> MANAGER
    legacy SUPER_ADMIN -> ADMIN

Password note: legacy passwords are Spring Security bcrypt hashes. Django's
BCryptPasswordHasher (already in settings.PASSWORD_HASHERS) expects the
stored value prefixed with "bcrypt$" - same convention migrate_legacy_data.py
uses, so migrated users can log in with their existing password unchanged.

Usage:
    python manage.py import_legacy_employees --dry-run
    python manage.py import_legacy_employees
"""

from common.roles import Role
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from users.models import User

ROLE_REMAP = {
    "EMPLOYEE": Role.EMPLOYEE,
    "ADMIN": Role.MANAGER,
    "SUPER_ADMIN": Role.ADMIN,
}


class DryRunRollback(Exception):
    pass


def _dictfetchall(cursor):
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


class Command(BaseCommand):
    help = "Imports active employee accounts from the legacy tracking.peoplehr.cloud database."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Roll back at the end instead of committing.")

    def handle(self, *args, **options):
        if "legacy" not in connections.databases:
            raise CommandError(
                "No 'legacy' database configured - set LEGACY_DB_NAME (and _USERNAME/_PASSWORD/_HOST/_PORT) in .env."
            )

        dry_run = options["dry_run"]

        with connections["legacy"].cursor() as cursor:
            cursor.execute(
                """
                SELECT id, first_name, last_name, email, phone, date_of_birth, nid,
                       address_line, division_id, district_id, role, password,
                       is_account_completed, created_at, updated_at
                FROM table_user_identity
                WHERE is_deleted = false
                """
            )
            legacy_rows = _dictfetchall(cursor)

        existing_emails = set(User.objects.values_list("email", flat=True))

        created_by_role = {}
        skipped_duplicate_emails = []

        try:
            with transaction.atomic():
                for row in legacy_rows:
                    email = row["email"]
                    if not email or email in existing_emails:
                        skipped_duplicate_emails.append(email)
                        continue

                    new_role = ROLE_REMAP.get(row["role"], Role.EMPLOYEE)

                    password_hash = row["password"] or ""
                    if password_hash and not password_hash.startswith("bcrypt$"):
                        password_hash = f"bcrypt${password_hash}"

                    User.objects.create(
                        password=password_hash,
                        first_name=row["first_name"],
                        last_name=row["last_name"],
                        email=email,
                        phone=row["phone"],
                        date_of_birth=row["date_of_birth"],
                        nid=row["nid"],
                        address_line=row["address_line"],
                        division_id=row["division_id"],
                        district_id=row["district_id"],
                        role=new_role,
                        is_account_completed=bool(row["is_account_completed"]),
                        is_deleted=False,
                        is_active=True,
                        is_staff=new_role == Role.ADMIN,
                        created_at=row["created_at"],
                        updated_at=row["updated_at"],
                    )
                    existing_emails.add(email)
                    created_by_role[new_role] = created_by_role.get(new_role, 0) + 1

                if dry_run:
                    raise DryRunRollback()
        except DryRunRollback:
            self.stdout.write(self.style.WARNING("DRY RUN - rolled back, nothing was committed.\n"))

        self.stdout.write(f"Legacy active rows seen: {len(legacy_rows)}")
        self.stdout.write(self.style.SUCCESS(f"Created: {sum(created_by_role.values())}"))
        for role, count in created_by_role.items():
            self.stdout.write(f"  {role}: {count}")
        self.stdout.write(f"Skipped (email already exists): {len(skipped_duplicate_emails)}")
        for email in skipped_duplicate_emails:
            self.stdout.write(f"  {email}")
