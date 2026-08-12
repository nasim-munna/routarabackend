from django.contrib import admin

from .models import Conversation, ConversationParticipant, Message, MessageSeen


class ConversationParticipantInline(admin.TabularInline):
    model = ConversationParticipant
    extra = 0


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "contains_super_admin", "last_message", "updated_at")
    list_filter = ("contains_super_admin",)
    inlines = [ConversationParticipantInline]


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "sender", "created_at")
    search_fields = ("message",)


@admin.register(MessageSeen)
class MessageSeenAdmin(admin.ModelAdmin):
    list_display = ("id", "message", "user", "seen_at")
