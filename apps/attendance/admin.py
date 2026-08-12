from django.contrib import admin

from .models import Attendance


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "type", "date", "timestamp")
    list_filter = ("type", "date")
    search_fields = ("user__email",)
    date_hierarchy = "date"
