"""
One WebSocket connection handles both live-location updates and presence
heartbeats - mirroring how the legacy Kotlin app kept a single STOMP
connection open (via LocationForegroundService) and multiplexed several
destinations (/app/location, /app/heartbeat) over it. Message shape:

    {"type": "location.update", "lat": 23.81, "lng": 90.41, "mock": false, "acc": 12.0}

(`mock` and `acc` come from app 1.3.0 and later.)
    {"type": "heartbeat"}
"""

import json
import time

from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings

from common.roles import Role
from common.authentication import paused_message
from tenancy.context import set_company

from . import gps
from .models import GpsAlert
from .redis_client import LIVE_INDEX_KEY, get_async_client, live_alert_key, live_location_key

# Every connected socket used to join one global "tracking" group, so a
# single location ping fanned out to every connected client - Employees
# included, even though _can_view() always drops it for them. At real scale
# (hundreds of concurrently checked-in Employees, each ping every ~5s) that's
# O(senders x all-connected-sockets) message dispatches for a value only the
# Admin/Super Admin/Manager viewers ever consume. Scoping group membership to
# only those roles turns it into O(senders x actual-viewers) instead -
# Employees now only ever SEND on this socket, never subscribe to broadcasts.
#
# Groups are per company, so a company's admins only ever hear their own reps.


def _all_group(company_id):
    return f"tracking_{company_id}_all"


def _division_group(company_id, division_id):
    return f"tracking_{company_id}_division_{division_id}"


class TrackingConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope["user"]
        if user.is_anonymous or getattr(user, "is_deleted", False):
            await self.close(code=4401)
            return

        if not user.company_id or paused_message(user):
            await self.close(code=4403)
            return

        self.user = user
        self.user_id = user.id
        self.company_id = user.company_id
        set_company(self.company_id)
        await self._join_viewer_group()
        await self.accept()

    async def disconnect(self, close_code):
        # Deliberately not clearing presence/location here - both are
        # timeout-based (Redis TTL), matching the legacy design where
        # disconnect never affected presence/location cache state either.
        await self._leave_viewer_group()

    async def _join_viewer_group(self):
        if self.user.role in (Role.SUPER_ADMIN, Role.ADMIN):
            await self.channel_layer.group_add(_all_group(self.company_id), self.channel_name)
        elif self.user.role == Role.MANAGER and self.user.division_id:
            await self.channel_layer.group_add(_division_group(self.company_id, self.user.division_id), self.channel_name)
        # Employees join nothing - they only ever send updates on this socket.

    async def _leave_viewer_group(self):
        if not hasattr(self, "user"):
            return
        if self.user.role in (Role.SUPER_ADMIN, Role.ADMIN):
            await self.channel_layer.group_discard(_all_group(self.company_id), self.channel_name)
        elif self.user.role == Role.MANAGER and self.user.division_id:
            await self.channel_layer.group_discard(_division_group(self.company_id, self.user.division_id), self.channel_name)

    async def receive_json(self, content, **kwargs):
        message_type = content.get("type")
        if message_type == "location.update":
            await self._handle_location_update(content)
        elif message_type == "heartbeat":
            await self._handle_heartbeat()

    async def _handle_location_update(self, content):
        lat, lng = content.get("lat"), content.get("lng")
        if not all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in (lat, lng)):
            return
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return
        mock = gps.parse_mock(content.get("mock"))
        accuracy = gps.parse_accuracy(content.get("acc"))
        now = time.time()

        client = get_async_client()
        previous_raw = await client.get(live_location_key(self.user_id))
        await self._check_live_point(client, previous_raw, lat, lng, mock, accuracy, now)

        # Internal cache payload (read back by location/tasks.py's flush
        # job) - kept separate from the client-facing broadcast shape below.
        cache_payload = {"lat": lat, "lng": lng, "synced_at": now, "mock": mock, "acc": accuracy}

        await client.set(
            live_location_key(self.user_id),
            json.dumps(cache_payload),
            ex=settings.LIVE_LOCATION_TTL_SECONDS,
        )
        await client.sadd(LIVE_INDEX_KEY, self.user_id)

        # Client-facing broadcast: matches the legacy LocationPayload.kt
        # shape/field names exactly (camelCase by hand - Channels consumers
        # bypass DRF's renderer) so the Kotlin app's existing MapFragment
        # rendering logic keeps working unchanged. self.user is the full
        # authenticated User instance already loaded by JWTAuthMiddleware
        # at connect time, so this needs no extra DB query.
        broadcast_payload = {
            "userId": self.user_id,
            "latitude": lat,
            "longitude": lng,
            "name": self.user.get_full_name(),
            "email": self.user.email,
            "phone": self.user.phone,
            "divisionId": self.user.division_id,
            "districtId": self.user.district_id,
            "syncTime": int(now * 1000),
            "mock": bool(mock),
        }
        event = {"type": "tracking.broadcast", "payload": broadcast_payload, "company_id": self.company_id}

        await self.channel_layer.group_send(_all_group(self.company_id), event)
        if self.user.division_id:
            await self.channel_layer.group_send(_division_group(self.company_id, self.user.division_id), event)

    async def _check_live_point(self, client, previous_raw, lat, lng, mock, accuracy, now):
        """Keeps an alert when a live point came from a fake GPS app, or when
        the rep got here from their last point faster than anyone can travel.
        At most one alert of each kind per rep every few minutes."""

        alerts = []
        if mock:
            alerts.append((GpsAlert.Kind.FAKE_GPS, ""))
        elif previous_raw:
            try:
                previous = json.loads(previous_raw)
                kmh = gps.jump_kmh(previous, lat, lng, accuracy, now - previous["synced_at"])
            except (ValueError, KeyError, TypeError):
                kmh = None
            if kmh is not None and not previous.get("mock"):
                alerts.append((GpsAlert.Kind.IMPOSSIBLE_JUMP, f"Moved at about {kmh} km/h"))

        for kind, detail in alerts:
            fresh = await client.set(live_alert_key(self.user_id, kind), 1, nx=True, ex=gps.LIVE_ALERT_GAP_SECONDS)
            if fresh:
                await self._save_alert(kind, lat, lng, detail)

    async def _save_alert(self, kind, lat, lng, detail):
        from asgiref.sync import sync_to_async

        from tenancy.context import use_company

        def save():
            with use_company(self.company_id):
                gps.record_alert(self.user, kind, GpsAlert.Source.LIVE, lat, lng, detail)

        await sync_to_async(save)()

    async def _handle_heartbeat(self):
        from asgiref.sync import sync_to_async

        from presence.utils import record_heartbeat

        await sync_to_async(record_heartbeat)(self.user_id)

    async def tracking_broadcast(self, event):
        """Handler for group_send({"type": "tracking.broadcast", ...}) - only
        Admin/Super Admin/Manager sockets are ever group members now, so this
        mostly just relays. _can_view stays as defense in depth (e.g. a
        Manager whose division changed mid-connection would still be
        filtered correctly rather than relying solely on stale group
        membership until their next reconnect)."""
        payload = event["payload"]
        if event.get("company_id") != self.company_id or not self._can_view(payload):
            return
        await self.send_json(payload)

    def _can_view(self, payload):
        role = self.user.role
        if role in (Role.SUPER_ADMIN, Role.ADMIN):
            return True
        if role == Role.MANAGER:
            return payload.get("divisionId") == self.user.division_id
        return False
