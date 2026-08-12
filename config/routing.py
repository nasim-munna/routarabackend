"""
Aggregates websocket_urlpatterns from every app that defines real-time
consumers. Populated in Phase 3 (location/presence) and Phase 5 (conversation).
"""

from conversation.routing import websocket_urlpatterns as conversation_websocket_urlpatterns
from location.routing import websocket_urlpatterns as location_websocket_urlpatterns

websocket_urlpatterns = [
    *location_websocket_urlpatterns,
    *conversation_websocket_urlpatterns,
]
