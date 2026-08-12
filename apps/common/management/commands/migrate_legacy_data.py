"""
One-time ETL: copies data from the legacy Spring Boot tables (still present
in the same Postgres database - see Phase 9 of the rewrite plan) into the
new Django-native tables, preserving every primary key so foreign keys
line up without remapping. Divisions/Districts are NOT touched here - they
were already seeded identically via `seed_divisions_districts` (Phase 2),
transcribed from the same source migration file.

Run with --dry-run first: does the full run inside a transaction, prints
row counts, then rolls back instead of committing.

IMPORTANT password-hash note: the legacy app used Spring Security's
BCryptPasswordEncoder (raw bcrypt, no SHA256 pre-hash). Django's
BCryptPasswordHasher (added to settings.PASSWORD_HASHERS) expects the
stored value prefixed with "bcrypt$" - this command adds that prefix, so
migrated users can log in with their existing password unchanged.

Usage:
    python manage.py migrate_legacy_data --dry-run
    python manage.py migrate_legacy_data
"""

import json

from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand
from django.db import connection, transaction


class DryRunRollback(Exception):
    pass


def _dictfetchall(cursor):
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _reset_sequence(table, column="id"):
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT setval(pg_get_serial_sequence('{table}', '{column}'), "
            f"COALESCE((SELECT MAX({column}) FROM {table}), 1), "
            f"(SELECT MAX({column}) FROM {table}) IS NOT NULL)"
        )


class Command(BaseCommand):
    help = "Migrates data from the legacy Spring Boot tables into the new Django schema."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Roll back at the end instead of committing.")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        counts = {}

        try:
            with transaction.atomic():
                counts["users"] = self._migrate_users()
                counts["location_snapshots"] = self._migrate_location_snapshots()
                counts["attendance"] = self._migrate_attendance()
                counts["conversations"] = self._migrate_conversations()
                counts["conversation_participants"] = self._migrate_conversation_participants()
                counts["messages"] = self._migrate_messages()
                counts["message_seen"] = self._migrate_message_seen()
                self._backfill_conversation_last_message()

                if dry_run:
                    raise DryRunRollback()
        except DryRunRollback:
            self.stdout.write(self.style.WARNING("DRY RUN - rolled back, nothing was committed."))

        for label, count in counts.items():
            self.stdout.write(self.style.SUCCESS(f"{label}: {count} row(s)"))

    # ── Users ─────────────────────────────────────────────────────────────

    def _migrate_users(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, first_name, last_name, email, phone, date_of_birth, nid,
                       address_line, division_id, district_id, role, password,
                       is_account_completed, is_deleted, created_at, updated_at
                FROM table_user_identity
                """
            )
            rows = _dictfetchall(cursor)

        with connection.cursor() as cursor:
            for row in rows:
                password_hash = row["password"] or ""
                if password_hash and not password_hash.startswith("bcrypt$"):
                    password_hash = f"bcrypt${password_hash}"

                is_deleted = bool(row["is_deleted"])
                cursor.execute(
                    """
                    INSERT INTO users_user
                        (id, password, last_login, is_superuser, first_name, last_name, email,
                         phone, date_of_birth, nid, address_line, division_id, district_id,
                         role, is_account_completed, is_deleted, is_active, is_staff,
                         created_at, updated_at)
                    VALUES
                        (%(id)s, %(password)s, NULL, false, %(first_name)s, %(last_name)s, %(email)s,
                         %(phone)s, %(date_of_birth)s, %(nid)s, %(address_line)s, %(division_id)s,
                         %(district_id)s, %(role)s, %(is_account_completed)s, %(is_deleted)s,
                         %(is_active)s, %(is_staff)s, %(created_at)s, %(updated_at)s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    {
                        "id": row["id"],
                        "password": password_hash,
                        "first_name": row["first_name"],
                        "last_name": row["last_name"],
                        "email": row["email"],
                        "phone": row["phone"],
                        "date_of_birth": row["date_of_birth"],
                        "nid": row["nid"],
                        "address_line": row["address_line"],
                        "division_id": row["division_id"],
                        "district_id": row["district_id"],
                        "role": row["role"],
                        "is_account_completed": bool(row["is_account_completed"]),
                        "is_deleted": is_deleted,
                        "is_active": not is_deleted,
                        "is_staff": row["role"] in ("SUPER_ADMIN", "ADMIN"),
                        "created_at": row["created_at"],
                        "updated_at": row["updated_at"],
                    },
                )
        _reset_sequence("users_user")
        return len(rows)

    # ── Location snapshots ───────────────────────────────────────────────

    def _migrate_location_snapshots(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, latitude, longitude, user_id, created_at FROM table_location_snapshot")
            rows = _dictfetchall(cursor)

        with connection.cursor() as cursor:
            for row in rows:
                point = Point(row["longitude"], row["latitude"], srid=4326) if row["latitude"] is not None else None
                cursor.execute(
                    """
                    INSERT INTO location_locationsnapshot (id, user_id, latitude, longitude, location, created_at)
                    VALUES (%(id)s, %(user_id)s, %(latitude)s, %(longitude)s, %(location)s, %(created_at)s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    {
                        "id": row["id"],
                        "user_id": row["user_id"],
                        "latitude": row["latitude"],
                        "longitude": row["longitude"],
                        "location": point.ewkt if point else None,
                        "created_at": row["created_at"],
                    },
                )
        _reset_sequence("location_locationsnapshot")
        return len(rows)

    # ── Attendance ────────────────────────────────────────────────────────

    def _migrate_attendance(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, user_id, date, timestamp, type, created_at, updated_at FROM table_attendance"
            )
            rows = _dictfetchall(cursor)

        with connection.cursor() as cursor:
            for row in rows:
                cursor.execute(
                    """
                    INSERT INTO attendance_attendance (id, user_id, date, timestamp, type, created_at, updated_at)
                    VALUES (%(id)s, %(user_id)s, %(date)s, %(timestamp)s, %(type)s, %(created_at)s, %(updated_at)s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    row,
                )
        _reset_sequence("attendance_attendance")
        return len(rows)

    # ── Conversations (without last_message - backfilled after messages) ───

    def _migrate_conversations(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, name, contains_super_admin, created_at, updated_at FROM table_conversation")
            rows = _dictfetchall(cursor)

        with connection.cursor() as cursor:
            for row in rows:
                cursor.execute(
                    """
                    INSERT INTO conversation_conversation
                        (id, name, contains_super_admin, last_message_id, created_at, updated_at)
                    VALUES (%(id)s, %(name)s, %(contains_super_admin)s, NULL, %(created_at)s, %(updated_at)s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    row,
                )
        return len(rows)

    def _migrate_conversation_participants(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, conversation_id, user_id, role, joined_at FROM table_conversation_participant"
            )
            rows = _dictfetchall(cursor)

        with connection.cursor() as cursor:
            for row in rows:
                cursor.execute(
                    """
                    INSERT INTO conversation_conversationparticipant (id, conversation_id, user_id, role, joined_at)
                    VALUES (%(id)s, %(conversation_id)s, %(user_id)s, %(role)s, %(joined_at)s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    row,
                )
        _reset_sequence("conversation_conversationparticipant")
        return len(rows)

    def _migrate_messages(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, conversation_id, sender_id, message, created_at, updated_at FROM table_message"
            )
            rows = _dictfetchall(cursor)

        with connection.cursor() as cursor:
            for row in rows:
                cursor.execute(
                    """
                    INSERT INTO conversation_message (id, conversation_id, sender_id, message, created_at, updated_at)
                    VALUES (%(id)s, %(conversation_id)s, %(sender_id)s, %(message)s, %(created_at)s, %(updated_at)s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    row,
                )
        _reset_sequence("conversation_message")
        return len(rows)

    def _migrate_message_seen(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, message_id, user_id, seen_at FROM table_message_seen")
            rows = _dictfetchall(cursor)

        with connection.cursor() as cursor:
            for row in rows:
                cursor.execute(
                    """
                    INSERT INTO conversation_messageseen (id, message_id, user_id, seen_at)
                    VALUES (%(id)s, %(message_id)s, %(user_id)s, %(seen_at)s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    row,
                )
        _reset_sequence("conversation_messageseen")
        return len(rows)

    def _backfill_conversation_last_message(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE conversation_conversation AS c
                SET last_message_id = legacy.last_message_id
                FROM table_conversation AS legacy
                WHERE c.id = legacy.id AND legacy.last_message_id IS NOT NULL
                """
            )
