from django.db.models import Q

from common.exceptions import ClientException
from common.roles import Role

from .models import Conversation, ConversationParticipant, Message, MessageSeen
from users.permissions import validate_can_start_conversation


def create_conversation(sender, receiver_id):
    """1:1 only. Idempotent: if the conversation already exists (e.g. one
    side previously left), re-adds whichever participant is missing rather
    than erroring - matches the legacy self-healing behavior."""

    from users.models import User

    if sender.id == receiver_id:
        raise ClientException("You cannot start a conversation with yourself.")

    receiver = User.objects.filter(pk=receiver_id, is_deleted=False).first()
    if receiver is None:
        raise ClientException("No user found with the provided receiver id.")

    validate_can_start_conversation(sender, receiver)

    conversation_id = Conversation.make_id(sender.id, receiver_id)
    conversation = Conversation.objects.filter(pk=conversation_id).first()

    if conversation is not None:
        existing_user_ids = set(conversation.participants.values_list("user_id", flat=True))
        for participant_user in (sender, receiver):
            if participant_user.id not in existing_user_ids:
                ConversationParticipant.objects.create(
                    conversation=conversation, user=participant_user, role=participant_user.role
                )
        return conversation, False

    contains_super_admin = sender.role == Role.SUPER_ADMIN or receiver.role == Role.SUPER_ADMIN
    conversation = Conversation.objects.create(
        id=conversation_id,
        name=f"{sender.first_name} and {receiver.first_name}",
        contains_super_admin=contains_super_admin,
    )
    ConversationParticipant.objects.create(conversation=conversation, user=sender, role=sender.role)
    ConversationParticipant.objects.create(conversation=conversation, user=receiver, role=receiver.role)
    return conversation, True


def leave_conversation(conversation_id, user):
    """Consolidates the legacy's duplicate delete/leave endpoints (identical
    logic, two routes) into one action: removes the caller as a participant.
    History (messages/read-receipts) is left intact for the other side."""

    conversation = Conversation.objects.filter(pk=conversation_id).first()
    if conversation is None:
        raise ClientException("Conversation does not exist.")

    deleted, _ = ConversationParticipant.objects.filter(conversation=conversation, user=user).delete()
    if deleted == 0:
        raise ClientException("Conversation does not belong to you.")


def get_conversations_queryset(user, search=None):
    """Deliberately does NOT filter out conversations with no messages yet
    (last_message is null) - the legacy system did, which meant a freshly
    created conversation was invisible until the first message arrived.
    That was a bug, not a feature (see rewrite-plan notes); this fixes it."""

    if user.role == Role.SUPER_ADMIN:
        # Own conversations + every conversation not already involving a
        # super admin (the "monitoring" view) - query-time, not a
        # participant row, matching the legacy design.
        queryset = Conversation.objects.filter(
            Q(participants__user=user) | Q(contains_super_admin=False)
        ).distinct().order_by("-updated_at")
    else:
        queryset = Conversation.objects.filter(participants__user=user).order_by("-updated_at")

    if search:
        # Matches on the OTHER participant's name/email (what the UI
        # actually displays), not the static Conversation.name field.
        # Computed as a separate id__in lookup rather than chaining
        # .exclude()/.filter() on the same "participants" relation directly -
        # participants is multi-valued per conversation, so chaining those
        # in one queryset either matches the caller's own name or silently
        # requires a second join that doesn't behave as a plain AND would.
        matching_ids = ConversationParticipant.objects.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(user__email__icontains=search)
        ).exclude(user=user).values_list("conversation_id", flat=True)
        queryset = queryset.filter(id__in=matching_ids)

    return queryset


def get_conversation_detail(conversation_id, user):
    conversation = Conversation.objects.filter(pk=conversation_id).first()
    if conversation is None:
        raise ClientException("Conversation does not exist.")

    is_participant = conversation.participants.filter(user=user).exists()
    if not is_participant:
        can_monitor = user.role == Role.SUPER_ADMIN and not conversation.contains_super_admin
        if not can_monitor:
            raise ClientException("You cannot view this conversation.")

    return conversation


def mark_messages_seen(conversation_id, user):
    conversation = get_conversation_detail(conversation_id, user)

    unseen_message_ids = (
        Message.objects.filter(conversation=conversation)
        .exclude(sender=user)
        .exclude(seen_entries__user=user)
        .values_list("id", flat=True)
    )
    MessageSeen.objects.bulk_create(
        [MessageSeen(message_id=message_id, user=user) for message_id in unseen_message_ids],
        ignore_conflicts=True,
    )
    return conversation


def send_message(conversation_id, user, text):
    text = str(text or "").strip()
    if not text:
        raise ClientException("Write a message first.")

    conversation = get_conversation_detail(conversation_id, user)
    if not conversation.participants.filter(user=user).exists():
        raise ClientException("You cannot post in this conversation.")

    message = Message.objects.create(conversation=conversation, sender=user, message=text[:2000])
    conversation.last_message = message
    conversation.save(update_fields=["last_message", "updated_at"])

    from notification.services import notify_new_message

    notify_new_message(
        {"sender": user.id, "sender_name": user.get_full_name() or user.email, "message": message.message, "conversation_id": conversation.id},
        list(conversation.participants.values_list("user_id", flat=True)),
    )
    return message
