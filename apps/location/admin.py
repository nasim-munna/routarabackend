from django.contrib import admin

from .models import LocationSnapshot


@admin.register(LocationSnapshot)
class LocationSnapshotAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "latitude", "longitude", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__email",)
    date_hierarchy = "created_at"
