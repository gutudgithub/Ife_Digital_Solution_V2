from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.http import HttpRequest

from apps.accounts.forms import AdminUserCreationForm, UserChangeForm
from apps.accounts.models import AccessLifecycleEvent, OwnerRegistration, StaffInvitation, User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    add_form = AdminUserCreationForm
    form = UserChangeForm
    ordering = ("email",)
    list_display = ("email", "full_name", "is_staff", "is_active")
    search_fields = ("email", "full_name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal information", {"fields": ("full_name",)}),
        (
            "Permissions",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "password1", "password2"),
            },
        ),
    )


@admin.register(OwnerRegistration)
class OwnerRegistrationAdmin(admin.ModelAdmin):
    list_display = ("user", "status", "expires_at", "consumed_at", "created_at")
    list_filter = ("status",)
    search_fields = ("user__email", "user__full_name", "requested_business_name")
    readonly_fields = (
        "user",
        "requested_business_name",
        "requested_branch_name",
        "terms_version",
        "privacy_version",
        "accepted_at",
        "token_digest",
        "expires_at",
        "consumed_at",
        "invalidated_at",
        "status",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object | None = None) -> bool:
        return False


@admin.register(StaffInvitation)
class StaffInvitationAdmin(admin.ModelAdmin):
    list_display = ("email", "business", "intended_role", "status", "expires_at")
    list_filter = ("status", "intended_role")
    search_fields = ("email", "intended_full_name", "business__name")
    readonly_fields = (
        "business",
        "email",
        "intended_full_name",
        "intended_role",
        "assigned_branch",
        "invited_by",
        "accepted_user",
        "created_membership",
        "token_digest",
        "expires_at",
        "consumed_at",
        "revoked_at",
        "invalidated_at",
        "status",
        "owner_note",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object | None = None) -> bool:
        return False


@admin.register(AccessLifecycleEvent)
class AccessLifecycleEventAdmin(admin.ModelAdmin):
    list_display = ("event_kind", "business", "actor_user", "target_user", "created_at")
    list_filter = ("event_kind", "outcome")
    search_fields = (
        "actor_user__email",
        "target_user__email",
        "business__name",
        "target_email_digest",
    )
    readonly_fields = (
        "business",
        "event_kind",
        "actor_user",
        "actor_membership",
        "target_user",
        "target_membership",
        "registration",
        "invitation",
        "branch",
        "target_email_digest",
        "outcome",
        "previous_state",
        "new_state",
        "reason",
        "created_at",
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object | None = None) -> bool:
        return False
