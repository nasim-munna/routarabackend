"""Six-digit codes that prove someone owns the email they sign up with.

A code lives in the cache for CODE_MINUTES, is stored only as a hash, and
dies after MAX_TRIES wrong guesses, so it can't be guessed by trying them
all. Asking again replaces the old code."""

import hashlib
import hmac
import secrets

from django.conf import settings
from django.core.cache import cache

from common import emails
from common.exceptions import ClientException

CODE_MINUTES = 15
MAX_TRIES = 5
RESEND_SECONDS = 60


def _key(email):
    return f"signup-code:{email.strip().lower()}"


def _hash(email, code):
    return hmac.new(settings.SECRET_KEY.encode(), f"{email.strip().lower()}:{code}".encode(), hashlib.sha256).hexdigest()


def send_code(email, company_name=""):
    """Emails a fresh code. Asking again within a minute is refused."""
    if cache.get(f"{_key(email)}:wait"):
        raise ClientException("We just sent a code. Please wait a minute before asking for another.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    cache.set(_key(email), {"hash": _hash(email, code), "tries": 0}, CODE_MINUTES * 60)
    cache.set(f"{_key(email)}:wait", True, RESEND_SECONDS)
    emails.send(
        email,
        f"{code} is your Metaboxsoft SalesTracker code",
        f"""Hello,

Your code to finish signing up{f" {company_name}" if company_name else ""} for Metaboxsoft SalesTracker is:

    {code}

It works for {CODE_MINUTES} minutes. If you didn't ask for it, ignore this email.

The Metaboxsoft team
""",
    )


def check_code(email, code):
    """Raises unless `code` is the one sent to `email`. A right code is used up."""
    entry = cache.get(_key(email))
    code = str(code or "").strip()
    if not entry:
        raise ClientException("This code has expired. Ask for a new one.")
    if not code or not hmac.compare_digest(entry["hash"], _hash(email, code)):
        entry["tries"] += 1
        if entry["tries"] >= MAX_TRIES:
            cache.delete(_key(email))
            raise ClientException("Too many wrong codes. Ask for a new one.")
        cache.set(_key(email), entry, CODE_MINUTES * 60)
        raise ClientException("That code isn't right. Check the email and try again.")
    cache.delete(_key(email))
