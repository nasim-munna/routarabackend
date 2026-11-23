import re

from django.db import IntegrityError
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler

# Names, codes and numbers are unique within each company. The database
# enforces it (constraints named unique_<model>_<field>_per_company), and this
# turns a clash into a normal "already used" error instead of a server error.
_PER_COMPANY = re.compile(r'"unique_[a-z]+_([a-z_]+)_per_company"')


class ClientException(APIException):
    """A client-caused error (bad input, not-found-by-business-rule, etc)."""

    status_code = 400
    default_detail = "Invalid request."
    default_code = "client_error"


class AuthException(APIException):
    """Authentication/authorization failure - matches the legacy AuthException
    semantics (expired/invalid token, insufficient role, soft-deleted user)."""

    status_code = 401
    default_detail = "You are not authorized to access this resource."
    default_code = "unauthorized"


def custom_exception_handler(exc, context):
    """Wraps DRF's default handler so every error response uses the same
    {success, message, data} envelope as success_response()/error_response()."""

    if isinstance(exc, IntegrityError):
        clash = _PER_COMPANY.search(str(exc))
        if clash is None:
            return None
        field = clash.group(1)
        message = f"This {field.replace('_', ' ')} is already used."
        return Response({"success": False, "message": message, "data": {field: [message]}}, status=400)

    response = exception_handler(exc, context)

    if response is None:
        return None

    detail = response.data
    if isinstance(detail, dict) and "detail" in detail:
        message = str(detail["detail"])
    elif isinstance(detail, list) and detail:
        message = str(detail[0])
    elif isinstance(detail, dict):
        # Serializer field errors - keep them in `data` for the client to
        # inspect per-field, but surface the first message at the top level too.
        first_key = next(iter(detail), None)
        first_val = detail.get(first_key) if first_key else None
        message = str(first_val[0]) if isinstance(first_val, list) and first_val else "Validation failed."
    else:
        message = "Something went wrong."

    response.data = {"success": False, "message": message, "data": detail}
    return response
