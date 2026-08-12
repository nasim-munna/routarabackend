from django.urls import path

from . import views

urlpatterns = [
    path("conversation", views.ConversationListView.as_view(), name="conversation-list"),
    path("conversation/start/<int:receiver_id>", views.StartConversationView.as_view(), name="conversation-start"),
    path("conversation/<str:conversation_id>/leave", views.LeaveConversationView.as_view(), name="conversation-leave"),
    path("conversation/<str:conversation_id>/detail", views.ConversationDetailView.as_view(), name="conversation-detail"),
    path("conversation/<str:conversation_id>/messages", views.ConversationMessageListView.as_view(), name="conversation-messages"),
    path("conversation/<str:conversation_id>/seen", views.MarkConversationSeenView.as_view(), name="conversation-seen"),
]
