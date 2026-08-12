"""
Consistent response envelope for the whole API: {success, message, data}.
Not a byte-for-byte port of the legacy Spring {status, message, data} shape -
the Kotlin app is being repointed/updated as part of this rewrite (see Phase
10), so we use a clean, modern envelope rather than preserving the old one.
"""

from rest_framework.response import Response


def success_response(message="Request completed successfully", data=None, status=200):
    return Response({"success": True, "message": message, "data": data}, status=status)


def error_response(message="Something went wrong", data=None, status=400):
    return Response({"success": False, "message": message, "data": data}, status=status)
