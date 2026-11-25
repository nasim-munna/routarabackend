from rest_framework.throttling import SimpleRateThrottle


class PerEmailThrottle(SimpleRateThrottle):
    """Limits how often one email address can be sent password emails, so the
    form can't be used to flood someone's inbox."""

    scope = "password_email_per_address"

    def get_cache_key(self, request, view):
        email = str(request.data.get("email") or "").strip().lower()
        return self.cache_format % {"scope": self.scope, "ident": email} if email else None


class LoginPerEmailThrottle(PerEmailThrottle):
    """Limits sign-in attempts for one email address, so its password can't
    be guessed by trying many in a row."""

    scope = "login_per_address"

