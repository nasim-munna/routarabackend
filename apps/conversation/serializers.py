from rest_framework import serializers

from .models import Conversation, Message


class MessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.CharField(source="sender.get_full_name", read_only=True)
    seen_by = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ("id", "conversation_id", "sender", "sender_name", "message", "seen_by", "created_at", "updated_at")
        read_only_fields = fields

    def get_seen_by(self, obj):
        return list(obj.seen_entries.values_list("user_id", flat=True))


class ConversationSerializer(serializers.ModelSerializer):
    last_message = serializers.SerializerMethodField()
    other_participant = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ("id", "name", "contains_super_admin", "last_message", "other_participant", "created_at", "updated_at")
        read_only_fields = fields

    def get_last_message(self, obj):
        if obj.last_message_id is None:
            return None
        return MessageSerializer(obj.last_message).data

    def get_other_participant(self, obj):
        request = self.context.get("request")
        if request is None:
            return None

        other = obj.participants.exclude(user_id=request.user.id).select_related("user").first()
        if other is None:
            return None

        from users.serializers import ContactSerializer

        return ContactSerializer(other.user).data
