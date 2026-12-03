from django.contrib import admin

from events.admin import ColabAdminOnly

from .models import Registration


@admin.register(Registration)
class RegistrationAdmin(ColabAdminOnly, admin.ModelAdmin):
    """Contacts are visible to CoLab admins only (FR-024). Places are claimed through the public form."""

    list_display = ("name", "phone", "event", "reference", "walk_in", "checked_in_at", "created_at")
    list_filter = ("event", "walk_in")
    search_fields = ("name", "phone", "reference")
    list_select_related = ("event",)
    readonly_fields = ("event", "phone", "reference", "walk_in", "created_at")

    def has_add_permission(self, request):
        return False
