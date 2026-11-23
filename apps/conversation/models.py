from django.db import models
from tenancy.models import CompanyOwned


class Conversation(CompanyOwned):
    """1:1 only (matches legacy design - no group chat anywhere in the
    recovered source despite the model technically allowing more
    participants). `id` is a deterministic "min(user_id)-max(user_id)"
    string, not a UUID - kept from the legacy design since it lets both
    sides find/recreate "their" conversation without a lookup table."""

    id = models.CharField(max_length=64, primary_key=True)
    name = models.CharField(max_length=255, null=True, blank=True)
    last_message = models.OneToOneField(
        "Message", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    contains_super_admin = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @staticmethod
    def make_id(user_id_a, user_id_b):
        low, high = sorted((int(user_id_a), int(user_id_b)))
        return f"{low}-{high}"

    def __str__(self):
        return self.id


class ConversationParticipant(CompanyOwned):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="conversation_memberships")
    role = models.CharField(max_length=20)  # role snapshotted at join time
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["conversation", "user"], name="uq_cp_conversation_user")
        ]

    def __str__(self):
        return f"{self.user_id} in {self.conversation_id}"


class Message(CompanyOwned):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="sent_messages")
    message = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["conversation", "created_at"])]

    def __str__(self):
        return f"Message #{self.pk} in {self.conversation_id}"


class MessageSeen(CompanyOwned):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="seen_entries")
    user = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="message_seen_entries")
    seen_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["message", "user"], name="uq_ms_message_user")]

    def __str__(self):
        return f"{self.user_id} saw message #{self.message_id}"
