from rest_framework.exceptions import APIException
from rest_framework_simplejwt.authentication import JWTAuthentication

from common.roles import Role

PAUSED_MESSAGES = {
    "SUSPENDED": "Your company's Metaboxsoft SalesTracker account is paused. Please contact Metaboxsoft to turn it back on.",
    "TRIAL_ENDED": "Your free trial has ended. Contact Metaboxsoft to choose a plan and keep going.",
    "UNPAID": "Your Metaboxsoft SalesTracker invoice is overdue. An admin can pay it from Billing to turn everything back on.",
    "CANCELLED": "Your company's Metaboxsoft SalesTracker plan has ended. An admin can choose a plan under Billing to turn everything back on.",
}


class NotInPlan(APIException):
    status_code = 403
    default_code = "module_not_in_plan"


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
        self.check_module(request, user)
        return result

    @staticmethod
    def check_module(request, user):
        """Parts of SalesTracker that aren't in the company's plan answer 403."""
        from billing.modules import MODULES, module_for_path

        if user.role == Role.PLATFORM_OWNER or user.company_id is None:
            return
        module = module_for_path(request.path)
        if module and not user.company.has_module(module):
            raise NotInPlan(
                f"{MODULES[module]['name']} isn't in your plan. An admin can move to a plan that has it under Billing."
            )
