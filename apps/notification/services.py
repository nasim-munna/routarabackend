"""
Notification triggers. Only new-chat-message exists today (parity with the
legacy system, whose only FCM call site was SocketServiceImpl.onReceivedMessage)
- future events (missed-checkin reminders, etc.) are a natural place to add
more functions here later, each dispatching its own `send_push_notification`
fan-out.
"""

from .tasks import send_push_notification


def notify_new_message(message_data, recipient_ids):
    sender_id = message_data.get("sender")
    sender_name = message_data.get("sender_name") or "New message"
    body = message_data.get("message") or ""
    conversation_id = message_data.get("conversation_id")

    for recipient_id in recipient_ids:
        if recipient_id == sender_id:
            continue
        send_push_notification.delay(
            recipient_id, sender_name, body, {"conversationId": str(conversation_id)}
        )
