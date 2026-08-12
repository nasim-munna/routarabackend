from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    ordering = ("-created_at",)
    list_display = ("email", "first_name", "last_name", "role", "division", "is_account_completed", "is_deleted", "is_active")
    list_filter = ("role", "division", "is_account_completed", "is_deleted", "is_active")
    search_fields = ("email", "first_name", "last_name", "phone", "nid")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "phone", "date_of_birth", "nid", "address_line")}),
        ("Assignment", {"fields": ("role", "division", "district")}),
        ("Status", {"fields": ("is_account_completed", "is_deleted", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login",)}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("email", "first_name", "last_name", "role", "password1", "password2"),
        }),
    )
