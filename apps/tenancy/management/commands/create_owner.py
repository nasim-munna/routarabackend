"""Creates the platform owner's login, which belongs to no company.

    python manage.py create_owner you@example.com

Asks for the password twice. For scripts, set ROUTARA_OWNER_PASSWORD instead.
"""

import getpass
import os

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from common.roles import Role
from tenancy.context import all_companies


class Command(BaseCommand):
    help = "Create the platform owner's login for the owner console."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--first-name", default="Platform")
        parser.add_argument("--last-name", default="Owner")

    def handle(self, *args, email, first_name, last_name, **options):
        from users.models import User

        email = User.objects.normalize_email(email)
        with all_companies():
            if User.objects.filter(email=email, role=Role.PLATFORM_OWNER).exists():
                raise CommandError(f"{email} is already a platform owner.")

        password = os.environ.get("ROUTARA_OWNER_PASSWORD") or self._ask_password()
        low, high = settings.PASSWORD_LENGTH_MINIMUM, settings.PASSWORD_LENGTH_MAXIMUM
        if not low <= len(password) <= high:
            raise CommandError(f"The password must be {low} to {high} characters long.")
        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages))

        User.objects.create_user(
            email=email, password=password, role=Role.PLATFORM_OWNER, first_name=first_name, last_name=last_name,
            is_account_completed=True,
        )
        self.stdout.write(self.style.SUCCESS(f"Platform owner {email} created. Sign in to the web panel to open the owner console."))

    def _ask_password(self):
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Password again: "):
            raise CommandError("The passwords don't match.")
        return password
