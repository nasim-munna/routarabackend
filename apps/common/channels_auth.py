"""
JWT authentication middleware for Django Channels.

Channels' built-in AuthMiddlewareStack only understands Django sessions.
Mobile clients authenticate with the same SimpleJWT access token used for
REST calls, passed as a query string parameter on the WebSocket URL
(e.g. wss://host/ws/tracking/?token=<access_token>), matching how the
legacy Spring app read the token from the STOMP CONNECT frame.
"""

from urllib.parse import parse_qs

from channels.auth import AuthMiddlewareStack
from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import UntypedToken


@database_sync_to_async
def get_user_from_token(token):
    from users.models import User

    try:
        validated_token = UntypedToken(token)
    except (InvalidToken, TokenError):
        return AnonymousUser()

    user_id = validated_token.get("user_id")
    try:
        return User.objects.select_related("company").get(id=user_id, is_deleted=False)
    except User.DoesNotExist:
        return AnonymousUser()


class JWTAuthMiddleware(BaseMiddleware):
    async def __call__(self, scope, receive, send):
        query_string = parse_qs(scope["query_string"].decode())
        token = query_string.get("token", [None])[0]

        scope["user"] = await get_user_from_token(token) if token else AnonymousUser()

        return await super().__call__(scope, receive, send)


def JWTAuthMiddlewareStack(inner):
    return JWTAuthMiddleware(AuthMiddlewareStack(inner))
