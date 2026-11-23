from django.contrib.auth.backends import ModelBackend
from django.db.models import F

from tenancy.context import all_companies

from .models import User


class EmailBackend(ModelBackend):
    """Signs a person in by email and password, in whichever of their
    companies they used last. The password is the same in all of them (see
    users/accounts.py), but each record is still checked on its own."""

    def authenticate(self, request, username=None, password=None, email=None, **kwargs):
        email = email or username or kwargs.get(User.USERNAME_FIELD)
        if not email or password is None:
            return None
        with all_companies():
            candidates = list(
                User.objects.filter(email=email, is_active=True).order_by(F("last_login").desc(nulls_last=True), "-id")
            )
        if not candidates:
            # Same work as a real check, so timing doesn't reveal unknown emails.
            User().set_password(password)
            return None
        for user in candidates:
            if user.check_password(password) and self.user_can_authenticate(user):
                return user
        return None

    def get_user(self, user_id):
        with all_companies():
            user = User.objects.filter(pk=user_id).first()
        return user if user and self.user_can_authenticate(user) else None
