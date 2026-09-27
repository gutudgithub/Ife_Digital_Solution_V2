import hashlib
import hmac
from datetime import timedelta
from io import StringIO

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import (
    AccessEventKind,
    AccessLifecycleEvent,
    OwnerRegistration,
    OwnerRegistrationStatus,
    StaffInvitationStatus,
    User,
)
from apps.accounts.services import (
    InvitationSubmission,
    RegistrationSubmission,
    accept_staff_invitation,
    complete_owner_registration,
    create_staff_invitation,
    record_administrative_recovery,
    resend_staff_invitation,
    revoke_staff_invitation,
    submit_owner_registration,
    update_staff_membership,
)
from apps.businesses.models import Branch, Business, BusinessMembership, MembershipRole


@override_settings(
    SELF_SERVICE_SIGNUP_ENABLED=True,
    PUBLIC_SITE_ORIGIN="https://retail.example.test",
)
class OwnerRegistrationServiceTests(TestCase):
    def submit(
        self,
        *,
        email: str = "new-owner@example.com",
    ) -> RegistrationSubmission:
        return submit_owner_registration(
            email=email,
            full_name="New Owner",
            password="strong-owner-password-284",
            business_name="New Fashion Shop",
            branch_name="Main Branch",
            terms_accepted=True,
        )

    def test_registration_has_no_authority_before_verification(self) -> None:
        submission = self.submit()

        self.assertIsNotNone(submission.registration)
        assert submission.registration is not None
        user = submission.registration.user
        self.assertFalse(user.is_active)
        self.assertFalse(user.business_memberships.exists())
        self.assertNotEqual(submission.registration.token_digest, submission.raw_token)
        self.assertNotIn(submission.raw_token, submission.registration.token_digest)
        self.assertEqual(
            AccessLifecycleEvent.objects.get().event_kind,
            AccessEventKind.OWNER_REGISTRATION_SUBMITTED,
        )

    def test_verification_creates_business_branch_and_owner_exactly_once(self) -> None:
        submission = self.submit()
        assert submission.registration is not None

        completed = complete_owner_registration(
            registration_id=submission.registration.id,
            raw_token=submission.raw_token,
        )

        self.assertTrue(completed.user.is_active)
        self.assertEqual(completed.membership.role, MembershipRole.OWNER)
        self.assertEqual(completed.membership.assigned_branch, completed.branch)
        self.assertEqual(Business.objects.count(), 1)
        self.assertEqual(Branch.objects.count(), 1)
        self.assertEqual(BusinessMembership.objects.count(), 1)
        with self.assertRaises(ValidationError):
            complete_owner_registration(
                registration_id=submission.registration.id,
                raw_token=submission.raw_token,
            )
        self.assertEqual(Business.objects.count(), 1)
        self.assertEqual(BusinessMembership.objects.count(), 1)

    def test_wrong_token_is_rejected_without_authority(self) -> None:
        submission = self.submit()
        assert submission.registration is not None

        with self.assertRaises(ValidationError):
            complete_owner_registration(
                registration_id=submission.registration.id,
                raw_token="wrong-token",
            )

        self.assertFalse(Business.objects.exists())
        submission.registration.user.refresh_from_db()
        self.assertFalse(submission.registration.user.is_active)

    def test_token_digest_is_bound_to_owner_registration_purpose(self) -> None:
        submission = self.submit()
        assert submission.registration is not None
        raw_token = "purpose-bound-token"
        submission.registration.token_digest = hmac.new(
            settings.SECRET_KEY.encode(),
            f"staff-invitation:{raw_token}".encode(),
            hashlib.sha256,
        ).hexdigest()
        submission.registration.save(update_fields=("token_digest", "updated_at"))

        with self.assertRaises(ValidationError):
            complete_owner_registration(
                registration_id=submission.registration.id,
                raw_token=raw_token,
            )

        self.assertFalse(Business.objects.exists())

    def test_resubmission_rotates_verification_token(self) -> None:
        first = self.submit()
        second = self.submit()
        assert first.registration is not None
        assert second.registration is not None

        self.assertEqual(first.registration.id, second.registration.id)
        with self.assertRaises(ValidationError):
            complete_owner_registration(
                registration_id=first.registration.id,
                raw_token=first.raw_token,
            )
        complete_owner_registration(
            registration_id=second.registration.id,
            raw_token=second.raw_token,
        )
        self.assertTrue(
            AccessLifecycleEvent.objects.filter(
                event_kind=AccessEventKind.OWNER_VERIFICATION_RESENT
            ).exists()
        )

    def test_expired_verification_retains_expiry_evidence(self) -> None:
        submission = self.submit()
        assert submission.registration is not None
        submission.registration.expires_at = timezone.now() - timedelta(seconds=1)
        submission.registration.save(update_fields=("expires_at", "updated_at"))

        with self.assertRaises(ValidationError):
            complete_owner_registration(
                registration_id=submission.registration.id,
                raw_token=submission.raw_token,
            )

        submission.registration.refresh_from_db()
        self.assertEqual(submission.registration.status, OwnerRegistrationStatus.EXPIRED)
        self.assertTrue(
            AccessLifecycleEvent.objects.filter(
                event_kind=AccessEventKind.OWNER_REGISTRATION_EXPIRED
            ).exists()
        )

    def test_existing_active_email_gets_generic_no_op(self) -> None:
        User.objects.create_user(
            email="new-owner@example.com",
            password="existing-password-284",
            full_name="Existing",
        )

        submission = self.submit(email="NEW-OWNER@example.com")

        self.assertIsNone(submission.registration)
        self.assertEqual(submission.raw_token, "")
        self.assertFalse(OwnerRegistration.objects.exists())

    def test_authority_created_after_submission_invalidates_registration(self) -> None:
        submission = self.submit()
        assert submission.registration is not None
        user = submission.registration.user
        user.is_active = True
        user.save(update_fields=("is_active",))

        with self.assertRaises(ValidationError):
            complete_owner_registration(
                registration_id=submission.registration.id,
                raw_token=submission.raw_token,
            )

        submission.registration.refresh_from_db()
        self.assertEqual(
            submission.registration.status,
            OwnerRegistrationStatus.INVALIDATED,
        )
        self.assertTrue(
            AccessLifecycleEvent.objects.filter(
                event_kind=AccessEventKind.OWNER_REGISTRATION_INVALIDATED,
                registration=submission.registration,
            ).exists()
        )

    @override_settings(SELF_SERVICE_SIGNUP_ENABLED=False)
    def test_disabled_self_service_rejects_submission(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.submit()


class StaffAccessServiceTests(TestCase):
    def setUp(self) -> None:
        self.business = Business.objects.create(name="Owner Shop", slug="owner-shop")
        self.branch = Branch.objects.create(
            business=self.business,
            name="Main",
            code="main",
        )
        self.second_branch = Branch.objects.create(
            business=self.business,
            name="Second",
            code="second",
        )
        self.owner_user = User.objects.create_user(
            email="owner@example.com",
            password="strong-owner-password-284",
            full_name="Owner",
        )
        self.owner = BusinessMembership.objects.create(
            business=self.business,
            user=self.owner_user,
            assigned_branch=self.branch,
            role=MembershipRole.OWNER,
        )

    def invite(
        self,
        *,
        actor: BusinessMembership | None = None,
        email: str = "cashier@example.com",
        role: str = MembershipRole.CASHIER,
        branch: Branch | None = None,
    ) -> InvitationSubmission:
        return create_staff_invitation(
            actor=actor or self.owner,
            email=email,
            full_name="New Cashier",
            intended_role=role,
            assigned_branch=self.branch if branch is None else branch,
            owner_note="Pilot till",
        )

    def test_owner_invites_and_staff_accepts_once(self) -> None:
        submission = self.invite()
        self.assertNotIn(submission.raw_token, submission.invitation.token_digest)

        accepted = accept_staff_invitation(
            invitation_id=submission.invitation.id,
            raw_token=submission.raw_token,
            password="strong-cashier-password-284",
        )

        self.assertEqual(accepted.membership.business, self.business)
        self.assertEqual(accepted.membership.role, MembershipRole.CASHIER)
        self.assertEqual(accepted.membership.assigned_branch, self.branch)
        submission.invitation.refresh_from_db()
        self.assertEqual(submission.invitation.status, StaffInvitationStatus.ACCEPTED)
        with self.assertRaises(ValidationError):
            accept_staff_invitation(
                invitation_id=submission.invitation.id,
                raw_token=submission.raw_token,
                password="strong-cashier-password-284",
            )
        self.assertEqual(
            BusinessMembership.objects.filter(user=accepted.user).count(),
            1,
        )

    def test_resend_invalidates_previous_token(self) -> None:
        original = self.invite()
        resent = resend_staff_invitation(
            actor=self.owner,
            invitation_id=original.invitation.id,
        )

        with self.assertRaises(ValidationError):
            accept_staff_invitation(
                invitation_id=original.invitation.id,
                raw_token=original.raw_token,
                password="strong-cashier-password-284",
            )
        accepted = accept_staff_invitation(
            invitation_id=resent.invitation.id,
            raw_token=resent.raw_token,
            password="strong-cashier-password-284",
        )
        self.assertEqual(accepted.membership.role, MembershipRole.CASHIER)

    def test_revoke_invalidates_invitation(self) -> None:
        submission = self.invite()

        revoke_staff_invitation(
            actor=self.owner,
            invitation_id=submission.invitation.id,
        )

        with self.assertRaises(ValidationError):
            accept_staff_invitation(
                invitation_id=submission.invitation.id,
                raw_token=submission.raw_token,
                password="strong-cashier-password-284",
            )
        submission.invitation.refresh_from_db()
        self.assertEqual(submission.invitation.status, StaffInvitationStatus.REVOKED)

    def test_expired_invitation_retains_evidence(self) -> None:
        submission = self.invite()
        submission.invitation.expires_at = timezone.now() - timedelta(seconds=1)
        submission.invitation.save(update_fields=("expires_at", "updated_at"))

        with self.assertRaises(ValidationError):
            accept_staff_invitation(
                invitation_id=submission.invitation.id,
                raw_token=submission.raw_token,
                password="strong-cashier-password-284",
            )

        submission.invitation.refresh_from_db()
        self.assertEqual(submission.invitation.status, StaffInvitationStatus.EXPIRED)
        self.assertTrue(
            AccessLifecycleEvent.objects.filter(
                event_kind=AccessEventKind.INVITATION_EXPIRED
            ).exists()
        )

    def test_branch_deactivation_after_invitation_invalidates_with_evidence(self) -> None:
        submission = self.invite()
        self.branch.is_active = False
        self.branch.save(update_fields=("is_active", "updated_at"))

        with self.assertRaises(ValidationError):
            accept_staff_invitation(
                invitation_id=submission.invitation.id,
                raw_token=submission.raw_token,
                password="strong-cashier-password-284",
            )

        submission.invitation.refresh_from_db()
        self.assertEqual(submission.invitation.status, StaffInvitationStatus.INVALIDATED)
        self.assertTrue(
            AccessLifecycleEvent.objects.filter(
                event_kind=AccessEventKind.INVITATION_INVALIDATED,
                invitation=submission.invitation,
                reason="branch_inactive",
            ).exists()
        )

    def test_non_owner_cannot_invite_or_change_access(self) -> None:
        manager_user = User.objects.create_user(
            email="manager@example.com",
            password="strong-manager-password-284",
            full_name="Manager",
        )
        manager = BusinessMembership.objects.create(
            business=self.business,
            user=manager_user,
            assigned_branch=None,
            role=MembershipRole.MANAGER,
        )

        with self.assertRaises(PermissionDenied):
            self.invite(actor=manager)
        with self.assertRaises(PermissionDenied):
            update_staff_membership(
                actor=manager,
                membership_id=manager.id,
                role=MembershipRole.CASHIER,
                assigned_branch=self.branch,
                is_active=True,
                reason="Change role",
            )

    def test_cashier_invitation_requires_same_business_active_branch(self) -> None:
        other_business = Business.objects.create(name="Other", slug="other")
        other_branch = Branch.objects.create(
            business=other_business,
            name="Other",
            code="other",
        )

        with self.assertRaises(ValidationError):
            self.invite(branch=other_branch)

        self.branch.is_active = False
        self.branch.save(update_fields=("is_active", "updated_at"))
        with self.assertRaises(ValidationError):
            self.invite(email="second@example.com")

    def test_owner_changes_role_branch_and_activation_with_evidence(self) -> None:
        submission = self.invite()
        accepted = accept_staff_invitation(
            invitation_id=submission.invitation.id,
            raw_token=submission.raw_token,
            password="strong-cashier-password-284",
        )

        updated = update_staff_membership(
            actor=self.owner,
            membership_id=accepted.membership.id,
            role=MembershipRole.STOCK_EMPLOYEE,
            assigned_branch=self.second_branch,
            is_active=False,
            reason="Moved to stock control",
        )

        self.assertEqual(updated.role, MembershipRole.STOCK_EMPLOYEE)
        self.assertEqual(updated.assigned_branch, self.second_branch)
        self.assertFalse(updated.is_active)
        kinds = set(
            AccessLifecycleEvent.objects.filter(target_membership=accepted.membership).values_list(
                "event_kind", flat=True
            )
        )
        self.assertIn(AccessEventKind.MEMBERSHIP_ROLE_CHANGED, kinds)
        self.assertIn(AccessEventKind.MEMBERSHIP_BRANCH_CHANGED, kinds)
        self.assertIn(AccessEventKind.MEMBERSHIP_DEACTIVATED, kinds)

    def test_owner_membership_cannot_be_changed_through_staff_service(self) -> None:
        with self.assertRaises(ValidationError):
            update_staff_membership(
                actor=self.owner,
                membership_id=self.owner.id,
                role=MembershipRole.MANAGER,
                assigned_branch=None,
                is_active=False,
                reason="Not allowed",
            )

    def test_existing_user_cannot_receive_second_business_invitation(self) -> None:
        User.objects.create_user(
            email="cashier@example.com",
            password="existing-password-284",
            full_name="Existing User",
        )

        with self.assertRaises(ValidationError):
            self.invite()

    def test_user_created_after_invitation_invalidates_with_evidence(self) -> None:
        submission = self.invite()
        User.objects.create_user(
            email=submission.invitation.email,
            password="existing-password-284",
            full_name="Existing User",
        )

        with self.assertRaises(ValidationError):
            accept_staff_invitation(
                invitation_id=submission.invitation.id,
                raw_token=submission.raw_token,
                password="strong-cashier-password-284",
            )

        submission.invitation.refresh_from_db()
        self.assertEqual(submission.invitation.status, StaffInvitationStatus.INVALIDATED)
        self.assertTrue(
            AccessLifecycleEvent.objects.filter(
                event_kind=AccessEventKind.INVITATION_INVALIDATED,
                invitation=submission.invitation,
                reason="user_already_exists",
            ).exists()
        )


class AccessLifecycleEventTests(TestCase):
    def test_event_cannot_be_updated_or_deleted_normally(self) -> None:
        event = AccessLifecycleEvent.objects.create(
            event_kind=AccessEventKind.OWNER_REGISTRATION_SUBMITTED,
            outcome="completed",
        )
        event.outcome = "changed"

        with self.assertRaises(ValidationError):
            event.save()
        with self.assertRaises(ValidationError):
            event.delete()


class AdministrativeRecoveryTests(TestCase):
    def setUp(self) -> None:
        self.actor = User.objects.create_superuser(
            email="platform-admin@example.com",
            password="strong-platform-password-284",
            full_name="Platform Admin",
        )
        self.target = User.objects.create_user(
            email="recovery-target@example.com",
            password="strong-target-password-284",
            full_name="Recovery Target",
        )
        business = Business.objects.create(name="Recovery Shop", slug="recovery-shop")
        branch = Branch.objects.create(business=business, name="Main", code="main")
        self.membership = BusinessMembership.objects.create(
            business=business,
            user=self.target,
            assigned_branch=branch,
            role=MembershipRole.CASHIER,
        )

    def test_platform_administrator_records_recovery_evidence(self) -> None:
        event = record_administrative_recovery(
            actor=self.actor,
            target=self.target,
            membership=self.membership,
            reason="Identity verified through approved support procedure",
            outcome="completed",
        )

        self.assertEqual(event.event_kind, AccessEventKind.ADMINISTRATIVE_RECOVERY)
        self.assertEqual(event.business, self.membership.business)
        self.assertEqual(event.target_membership, self.membership)
        self.assertEqual(event.actor_user, self.actor)

    def test_non_staff_cannot_record_administrative_recovery(self) -> None:
        with self.assertRaises(PermissionDenied):
            record_administrative_recovery(
                actor=self.target,
                target=self.target,
                membership=self.membership,
                reason="Not authorized",
                outcome="completed",
            )

    def test_management_command_records_recovery_evidence(self) -> None:
        output = StringIO()

        call_command(
            "record_administrative_recovery",
            actor_email=self.actor.email,
            target_email=self.target.email,
            membership_id=str(self.membership.id),
            reason="Approved out-of-band recovery",
            outcome="completed",
            stdout=output,
        )

        self.assertIn("Administrative recovery evidence recorded", output.getvalue())

    def test_management_command_rejects_non_staff_actor(self) -> None:
        with self.assertRaises(CommandError):
            call_command(
                "record_administrative_recovery",
                actor_email=self.target.email,
                target_email=self.target.email,
                reason="Not authorized",
                outcome="failed",
            )
