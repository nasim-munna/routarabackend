from rest_framework import generics
from rest_framework.views import APIView

from common.response import success_response

from . import services
from .serializers import ConversationSerializer, MessageSerializer


class StartConversationView(APIView):
    def post(self, request, receiver_id):
        conversation, created = services.create_conversation(request.user, receiver_id)
        message = "Conversation created successfully." if created else "Conversation already exists."
        data = ConversationSerializer(conversation, context={"request": request}).data
        return success_response(message, data)


class LeaveConversationView(APIView):
    def post(self, request, conversation_id):
        services.leave_conversation(conversation_id, request.user)
        return success_response("You have left the conversation successfully.")


class ConversationListView(generics.ListAPIView):
    serializer_class = ConversationSerializer

    def get_queryset(self):
        search = self.request.query_params.get("search")
        return services.get_conversations_queryset(self.request.user, search=search)


class ConversationDetailView(APIView):
    def get(self, request, conversation_id):
        conversation = services.get_conversation_detail(conversation_id, request.user)
        data = ConversationSerializer(conversation, context={"request": request}).data
        return success_response("Conversation detail retrieved successfully.", data)


class ConversationMessageListView(generics.ListAPIView):
    """`?latest=true` puts the newest first, so page 1 is the end of the chat."""

    serializer_class = MessageSerializer

    def get_queryset(self):
        conversation = services.get_conversation_detail(self.kwargs["conversation_id"], self.request.user)
        newest_first = self.request.query_params.get("latest") == "true"
        return conversation.messages.order_by("-id" if newest_first else "id")

    def post(self, request, conversation_id):
        message = services.send_message(conversation_id, request.user, request.data.get("message"))
        return success_response("Message sent.", MessageSerializer(message).data, status=201)


class MarkConversationSeenView(APIView):
    def post(self, request, conversation_id):
        services.mark_messages_seen(conversation_id, request.user)
        return success_response("Messages marked as seen.")
