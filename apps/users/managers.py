from django.contrib.auth.base_user import BaseUserManager

from tenancy.models import CompanyQuerySet


class UserQuerySet(CompanyQuerySet):
    # Signing in looks a user up by email before any company is known, so
    # with no company set this lists everyone instead of refusing.
    strict = False


class UserManager(BaseUserManager.from_queryset(UserQuerySet)):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Users must have an email address.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def get_by_natural_key(self, username):
        # Several companies can share one email. Signing in goes through
        # users.backends instead; this only answers "is the email taken here".
        found = self.filter(**{self.model.USERNAME_FIELD: username}).order_by("id").first()
        if found is None:
            raise self.model.DoesNotExist
        return found

    def create_user(self, email, password=None, **extra_fields):
        from common.roles import Role

        extra_fields.setdefault("role", Role.EMPLOYEE)
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        from common.roles import Role

        extra_fields["role"] = Role.SUPER_ADMIN
        extra_fields["is_staff"] = True
        extra_fields["is_superuser"] = True
        extra_fields["is_account_completed"] = True
        extra_fields.setdefault("first_name", "Super")
        extra_fields.setdefault("last_name", "Admin")
        return self._create_user(email, password, **extra_fields)
