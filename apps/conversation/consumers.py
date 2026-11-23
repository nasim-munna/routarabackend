"""
One WebSocket connection per user (group "user_{id}") carries chat send/seen
events plus the conversation-list-style broadcasts the legacy app pushed via
STOMP's convertAndSendToUser. Message shape:

    {"type": "message.send", "conversation_id": "3-17", "message": "hi"}
    {"type": "message.seen", "conversation_id": "3-17"}
"""

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from common.authentication import paused_message
from tenancy.context import set_company


class ChatConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope["user"]
        if user.is_anonymous or getattr(user, "is_deleted", False):
            await self.close(code=4401)
            return

        if not user.company_id or paused_message(user):
            await self.close(code=4403)
            return

        # Every database call on this socket works for the user's company.
        set_company(user.company_id)
        self.user_id = user.id
        self.user_group = f"user_{self.user_id}"
        await self.channel_layer.group_add(self.user_group, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "user_group"):
            await self.channel_layer.group_discard(self.user_group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        message_type = content.get("type")
        if message_type == "message.send":
            await self._handle_send(content)
        elif message_type == "message.seen":
            await self._handle_seen(content)

    async def _handle_send(self, content):
        conversation_id = content.get("conversation_id")
        text = content.get("message")
        if not conversation_id or not text:
            await self.send_json({"type": "error", "message": "conversation_id and message are required."})
            return

        try:
            message_data, participant_ids, contains_super_admin = await self._persist_message(
                conversation_id, text
            )
        except Exception as exc:
            await self.send_json({"type": "error", "message": str(exc)})
            return

        for participant_id in participant_ids:
            await self.channel_layer.group_send(
                f"user_{participant_id}", {"type": "chat.message", "payload": message_data}
            )

        notify_recipient_ids = list(participant_ids)

        if not contains_super_admin:
            super_admin_ids = await self._get_super_admin_ids()
            for admin_id in super_admin_ids:
                if admin_id in participant_ids:
                    continue
                await self.channel_layer.group_send(
                    f"user_{admin_id}", {"type": "chat.message", "payload": message_data}
                )
                notify_recipient_ids.append(admin_id)

        from notification.services import notify_new_message

        notify_new_message(message_data, notify_recipient_ids)

    @database_sync_to_async
    def _persist_message(self, conversation_id, text):
        from .models import Message
        from .serializers import MessageSerializer
        from .services import get_conversation_detail

        user = self.scope["user"]
        conversation = get_conversation_detail(conversation_id, user)

        message = Message.objects.create(conversation=conversation, sender=user, message=text)
        conversation.last_message = message
        conversation.save(update_fields=["last_message", "updated_at"])

        participant_ids = list(conversation.participants.values_list("user_id", flat=True))
        return MessageSerializer(message).data, participant_ids, conversation.contains_super_admin

    @database_sync_to_async
    def _get_super_admin_ids(self):
        from common.roles import Role
        from users.models import User

        return list(User.objects.filter(role=Role.SUPER_ADMIN, is_deleted=False).values_list("id", flat=True))

    async def _handle_seen(self, content):
        conversation_id = content.get("conversation_id")
        if not conversation_id:
            return

        try:
            participant_ids = await self._mark_seen(conversation_id)
        except Exception as exc:
            await self.send_json({"type": "error", "message": str(exc)})
            return

        for participant_id in participant_ids:
            await self.channel_layer.group_send(
                f"user_{participant_id}",
                {
                    "type": "chat.seen",
                    "payload": {"conversation_id": conversation_id, "user_id": self.user_id},
                },
            )

    @database_sync_to_async
    def _mark_seen(self, conversation_id):
        from .services import mark_messages_seen

        conversation = mark_messages_seen(conversation_id, self.scope["user"])
        return list(conversation.participants.values_list("user_id", flat=True))

    async def chat_message(self, event):
        await self.send_json({"type": "message.new", **event["payload"]})

    async def chat_seen(self, event):
        await self.send_json({"type": "message.seen", **event["payload"]})
