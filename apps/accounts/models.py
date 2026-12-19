import uuid
from collections.abc import Iterable
from typing import ClassVar

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.base import ModelBase
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.managers import UserManager


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(_("email address"), unique=True)
    full_name = models.CharField(_("full name"), max_length=150)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(default=timezone.now)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = ["full_name"]

    objects: ClassVar[UserManager] = UserManager()

    def __str__(self) -> str:
        return self.full_name or self.email


class OwnerRegistrationStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    COMPLETED = "completed", _("Completed")
    EXPIRED = "expired", _("Expired")
    INVALIDATED = "invalidated", _("Invalidated")


class OwnerRegistration(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owner_registration",
    )
    requested_business_name = models.CharField(max_length=160)
    requested_branch_name = models.CharField(max_length=120)
    terms_version = models.CharField(max_length=40)
    privacy_version = models.CharField(max_length=40)
    accepted_at = models.DateTimeField()
    token_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(blank=True, null=True)
    invalidated_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(
        max_length=16,
        choices=OwnerRegistrationStatus.choices,
        default=OwnerRegistrationStatus.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.user.email} — {self.get_status_display()}"


class StaffInvitationStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    ACCEPTED = "accepted", _("Accepted")
    REVOKED = "revoked", _("Revoked")
    EXPIRED = "expired", _("Expired")
    INVALIDATED = "invalidated", _("Invalidated")


class StaffInvitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        "businesses.Business",
        on_delete=models.PROTECT,
        related_name="staff_invitations",
    )
    email = models.EmailField()
    intended_full_name = models.CharField(max_length=150)
    intended_role = models.CharField(
        max_length=16,
        choices=(
            ("manager", _("Manager")),
            ("cashier", _("Cashier")),
            ("stock_employee", _("Stock employee")),
        ),
    )
    assigned_branch = models.ForeignKey(
        "businesses.Branch",
        on_delete=models.PROTECT,
        related_name="staff_invitations",
        blank=True,
        null=True,
    )
    invited_by = models.ForeignKey(
        "businesses.BusinessMembership",
        on_delete=models.PROTECT,
        related_name="sent_staff_invitations",
    )
    accepted_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="accepted_staff_invitations",
        blank=True,
        null=True,
    )
    created_membership = models.OneToOneField(
        "businesses.BusinessMembership",
        on_delete=models.PROTECT,
        related_name="accepted_invitation",
        blank=True,
        null=True,
    )
    token_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(blank=True, null=True)
    revoked_at = models.DateTimeField(blank=True, null=True)
    invalidated_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(
        max_length=16,
        choices=StaffInvitationStatus.choices,
        default=StaffInvitationStatus.PENDING,
    )
    owner_note = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("business", "email"),
                condition=Q(status=StaffInvitationStatus.PENDING),
                name="accounts_unique_pending_invitation_per_business_email",
            )
        ]

    def __str__(self) -> str:
        return f"{self.email} — {self.business} ({self.get_status_display()})"

    def clean(self) -> None:
        super().clean()
        if self.intended_role in {"cashier", "stock_employee"} and self.assigned_branch is None:
            raise ValidationError({"assigned_branch": _("This role requires an assigned branch.")})
        if (
            self.assigned_branch is not None
            and self.assigned_branch.business_id != self.business_id
        ):
            raise ValidationError(
                {"assigned_branch": _("The assigned branch must belong to this business.")}
            )
        if self.invited_by_id and self.invited_by.business_id != self.business_id:
            raise ValidationError(
                {"invited_by": _("The inviting owner must belong to this business.")}
            )


class AccessEventKind(models.TextChoices):
    OWNER_REGISTRATION_SUBMITTED = "owner_registration_submitted", _("Owner registration submitted")
    OWNER_VERIFICATION_RESENT = "owner_verification_resent", _("Owner verification resent")
    OWNER_REGISTRATION_COMPLETED = "owner_registration_completed", _("Owner registration completed")
    OWNER_REGISTRATION_EXPIRED = "owner_registration_expired", _("Owner registration expired")
    OWNER_REGISTRATION_INVALIDATED = (
        "owner_registration_invalidated",
        _("Owner registration invalidated"),
    )
    INVITATION_CREATED = "invitation_created", _("Invitation created")
    INVITATION_RESENT = "invitation_resent", _("Invitation resent")
    INVITATION_REVOKED = "invitation_revoked", _("Invitation revoked")
    INVITATION_ACCEPTED = "invitation_accepted", _("Invitation accepted")
    INVITATION_EXPIRED = "invitation_expired", _("Invitation expired")
    INVITATION_INVALIDATED = "invitation_invalidated", _("Invitation invalidated")
    MEMBERSHIP_ACTIVATED = "membership_activated", _("Membership activated")
    MEMBERSHIP_DEACTIVATED = "membership_deactivated", _("Membership deactivated")
    MEMBERSHIP_ROLE_CHANGED = "membership_role_changed", _("Membership role changed")
    MEMBERSHIP_BRANCH_CHANGED = "membership_branch_changed", _("Membership branch changed")
    PASSWORD_RESET_COMPLETED = "password_reset_completed", _("Password reset completed")
    ADMINISTRATIVE_RECOVERY = "administrative_recovery", _("Administrative recovery")


class AccessLifecycleEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        "businesses.Business",
        on_delete=models.PROTECT,
        related_name="access_lifecycle_events",
        blank=True,
        null=True,
    )
    event_kind = models.CharField(max_length=40, choices=AccessEventKind.choices)
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="access_events_as_actor",
        blank=True,
        null=True,
    )
    actor_membership = models.ForeignKey(
        "businesses.BusinessMembership",
        on_delete=models.PROTECT,
        related_name="access_events_as_actor",
        blank=True,
        null=True,
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="access_events_as_target",
        blank=True,
        null=True,
    )
    target_membership = models.ForeignKey(
        "businesses.BusinessMembership",
        on_delete=models.PROTECT,
        related_name="access_events_as_target",
        blank=True,
        null=True,
    )
    registration = models.ForeignKey(
        OwnerRegistration,
        on_delete=models.PROTECT,
        related_name="lifecycle_events",
        blank=True,
        null=True,
    )
    invitation = models.ForeignKey(
        StaffInvitation,
        on_delete=models.PROTECT,
        related_name="lifecycle_events",
        blank=True,
        null=True,
    )
    branch = models.ForeignKey(
        "businesses.Branch",
        on_delete=models.PROTECT,
        related_name="access_lifecycle_events",
        blank=True,
        null=True,
    )
    target_email_digest = models.CharField(max_length=64, blank=True)
    outcome = models.CharField(max_length=32, default="completed")
    previous_state = models.JSONField(default=dict, blank=True)
    new_state = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.get_event_kind_display()} — {self.created_at}"

    def save(
        self,
        *,
        force_insert: bool | tuple[ModelBase, ...] = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:
        if not self._state.adding:
            raise ValidationError(_("Access lifecycle events are immutable."))
        super().save(
            force_insert=force_insert,
            force_update=force_update,
            using=using,
            update_fields=update_fields,
        )

    def delete(
        self,
        using: str | None = None,
        keep_parents: bool = False,
    ) -> tuple[int, dict[str, int]]:
        raise ValidationError(_("Access lifecycle events cannot be deleted."))


class RecoveryCode(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64)
    issued_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Recovery code for account {self.user_id}"
