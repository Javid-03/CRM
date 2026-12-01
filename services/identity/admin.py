from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User


class ManagedUserAdmin(UserAdmin):
    def get_readonly_fields(self, request, obj=None):
        fields = ["is_superuser"]
        if obj and hasattr(obj, "platform_owner"):
            fields.extend(["is_active", "is_staff"])
        return fields

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and not (obj and hasattr(obj, "platform_owner"))


admin.site.unregister(User)
admin.site.register(User, ManagedUserAdmin)
