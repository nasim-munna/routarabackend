from .context import all_companies, reset, set_resolver

NO_COMPANY = 0


def _company_of(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None
    # Someone signed in with no company (the platform's own staff) matches no
    # company's data, rather than everyone's.
    return user.company_id or NO_COMPANY


class CompanyMiddleware:
    """Sets the company for each request from whoever is signed in.

    The company is worked out when data is first used, not here, because the
    API signs people in with a token inside the view, after middleware runs.
    Django REST framework copies the signed-in user onto the request, so by
    the time a view reads data, `request.user` is the right person.

    Django's admin site is for the platform owner and sees every company."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/admin/"):
            with all_companies():
                return self.get_response(request)
        token = set_resolver(lambda: _company_of(request))
        try:
            return self.get_response(request)
        finally:
            reset(token)
