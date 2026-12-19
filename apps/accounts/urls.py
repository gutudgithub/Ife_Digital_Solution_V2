from django.urls import path

from apps.accounts import recovery
from apps.accounts.views import (
    AccountPasswordChangeDoneView,
    AccountPasswordChangeView,
    AccountPasswordResetCompleteView,
    AccountPasswordResetConfirmView,
    AccountPasswordResetDoneView,
    AccountPasswordResetView,
    owner_registration,
    staff_access_list,
    staff_invitation_accept,
    staff_invitation_create,
    staff_invitation_resend,
    staff_invitation_revoke,
    staff_membership_update,
    verify_owner_registration,
)

app_name = "accounts"

urlpatterns = [
    path("recovery/create/", recovery.generate, name="recovery-create"),
    path("recovery/use/", recovery.redeem, name="recovery-use"),
    path("register/", owner_registration, name="owner-registration"),
    path(
        "register/verify/<uuid:registration_id>/<str:raw_token>/",
        verify_owner_registration,
        name="verify-owner-registration",
    ),
    path("staff/", staff_access_list, name="staff-access-list"),
    path("staff/invite/", staff_invitation_create, name="staff-invitation-create"),
    path(
        "staff/invitations/<uuid:invitation_id>/resend/",
        staff_invitation_resend,
        name="staff-invitation-resend",
    ),
    path(
        "staff/invitations/<uuid:invitation_id>/revoke/",
        staff_invitation_revoke,
        name="staff-invitation-revoke",
    ),
    path(
        "staff/invitations/<uuid:invitation_id>/<str:raw_token>/accept/",
        staff_invitation_accept,
        name="accept-staff-invitation",
    ),
    path(
        "staff/memberships/<uuid:membership_id>/",
        staff_membership_update,
        name="staff-membership-update",
    ),
    path(
        "password/change/",
        AccountPasswordChangeView.as_view(),
        name="password-change",
    ),
    path(
        "password/change/done/",
        AccountPasswordChangeDoneView.as_view(),
        name="password-change-done",
    ),
    path(
        "password/reset/",
        AccountPasswordResetView.as_view(),
        name="password-reset",
    ),
    path(
        "password/reset/done/",
        AccountPasswordResetDoneView.as_view(),
        name="password-reset-done",
    ),
    path(
        "password/reset/<uidb64>/<token>/",
        AccountPasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
    path(
        "password/reset/complete/",
        AccountPasswordResetCompleteView.as_view(),
        name="password-reset-complete",
    ),
]
