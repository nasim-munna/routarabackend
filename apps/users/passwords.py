"""Forgotten passwords and invitation links.

A link carries the person's record id and a one-time token. The token stops
working once the password changes, and after PASSWORD_RESET_TIMEOUT."""

from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from common import emails
from tenancy.context import all_companies

from .accounts import records_of
from .models import User


def password_link(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return emails.panel_link(f"/reset-password?uid={uid}&token={token}")


def user_from_link(uid, token):
    """The record a link was made for, or None if it is wrong or used up."""
    try:
        pk = int(force_str(urlsafe_base64_decode(uid)))
    except (TypeError, ValueError, OverflowError):
        return None
    with all_companies():
        user = User.objects.filter(pk=pk, is_active=True, is_deleted=False).first()
    if user is None or not default_token_generator.check_token(user, token):
        return None
    return user


def send_reset_link(email):
    """Emails a reset link if the email has a login. Says nothing either way,
    so the form can't be used to find out who has an account."""
    records = records_of(email)
    if not records:
        return
    person = records[0]
    emails.send(
        person.email,
        "Reset your Metaboxsoft SalesTracker password",
        f"""Hello {person.first_name or ""},

Someone asked to reset the password for {person.email} on Metaboxsoft SalesTracker. If that was you, choose a new password here:

{password_link(person)}

The link works for 3 days. If you didn't ask, you can ignore this email and your password stays the same.

The Metaboxsoft team
""",
    )


def send_invitation(user, company_name, joins_existing_login):
    if joins_existing_login:
        text = f"""Hello {user.first_name or ""},

You've been added to {company_name} on Metaboxsoft SalesTracker. Sign in with your usual email and password, then choose {company_name} from the company list in the web panel:

{emails.panel_link("/login")}

The Metaboxsoft team
"""
    else:
        text = f"""Hello {user.first_name or ""},

{company_name} has added you to Metaboxsoft SalesTracker. Your sign-in email is {user.email}.

Choose your password here (the link works for 3 days):
{password_link(user)}

Then sign in to the web panel at {emails.panel_link("/login")}, or to the SalesTracker mobile app if you work in the field. If the app asks for a company address, enter: {emails.company_address()}

The Metaboxsoft team
"""
    emails.send(user.email, f"You've been added to {company_name} on Metaboxsoft SalesTracker", text)
