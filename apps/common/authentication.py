from rest_framework.exceptions import APIException
from rest_framework_simplejwt.authentication import JWTAuthentication

from common.roles import Role

PAUSED_MESSAGES = {
    "SUSPENDED": "Your company's Metaboxsoft SalesTracker account is paused. Please contact Metaboxsoft to turn it back on.",
    "TRIAL_ENDED": "Your free trial has ended. Contact Metaboxsoft to choose a plan and keep going.",
    "UNPAID": "Your Metaboxsoft SalesTracker invoice is overdue. An admin can pay it from Billing to turn everything back on.",
}


class CompanyPaused(APIException):
    status_code = 402
    default_code = "company_paused"


def paused_message(user):
    """Why `user` can't work right now, or None. Platform owners never are."""
    if user.role == Role.PLATFORM_OWNER or user.company_id is None:
        return None
    reason = user.company.blocked_reason()
    return PAUSED_MESSAGES.get(reason) if reason else None


class CompanyJWTAuthentication(JWTAuthentication):
    """Token sign-in that also turns away people whose company is suspended or
    whose trial has ended. Views marked `allowed_when_paused` still answer, so
    the panel can show who is signed in and why they're stopped."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, _ = result
        view = (request.parser_context or {}).get("view")
        if not getattr(view, "allowed_when_paused", False):
            message = paused_message(user)
            if message:
                raise CompanyPaused(message)
        return result
