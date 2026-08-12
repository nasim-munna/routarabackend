from django.contrib import admin

from company.models import District, Division


@admin.register(Division)
class DivisionAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "bn_name")
    search_fields = ("name", "bn_name")


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "bn_name", "division", "latitude", "longitude")
    list_filter = ("division",)
    search_fields = ("name", "bn_name")
