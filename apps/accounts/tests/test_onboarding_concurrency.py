from queue import Queue
from threading import Barrier, Thread

from django.core.exceptions import ValidationError
from django.db import connections
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature

from apps.accounts.models import StaffInvitationStatus, User
from apps.accounts.services import (
    accept_staff_invitation,
    complete_owner_registration,
    create_staff_invitation,
    submit_owner_registration,
)
from apps.businesses.models import Branch, Business, BusinessMembership, MembershipRole


@skipUnlessDBFeature("has_select_for_update")
@override_settings(SELF_SERVICE_SIGNUP_ENABLED=True)
class OnboardingConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def test_concurrent_owner_verification_creates_one_tenant(self) -> None:
        submission = submit_owner_registration(
            email="concurrent-owner@example.com",
            full_name="Concurrent Owner",
            password="strong-owner-password-284",
            business_name="Concurrent Fashion",
            branch_name="Main",
            terms_accepted=True,
        )
        assert submission.registration is not None
        registration = submission.registration
        barrier = Barrier(2)
        successes: Queue[str] = Queue()
        errors: Queue[BaseException] = Queue()

        def verify() -> None:
            connections.close_all()
            try:
                barrier.wait()
                result = complete_owner_registration(
                    registration_id=registration.id,
                    raw_token=submission.raw_token,
                )
                successes.put(str(result.business.id))
            except BaseException as error:
                errors.put(error)
            finally:
                connections.close_all()

        threads = [Thread(target=verify), Thread(target=verify)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(successes.qsize(), 1)
        self.assertEqual(errors.qsize(), 1)
        self.assertIsInstance(errors.get(), ValidationError)
        self.assertEqual(Business.objects.count(), 1)
        self.assertEqual(Branch.objects.count(), 1)
        self.assertEqual(BusinessMembership.objects.count(), 1)

    def test_concurrent_invitation_acceptance_creates_one_membership(self) -> None:
        business = Business.objects.create(name="Concurrent Staff", slug="concurrent-staff")
        branch = Branch.objects.create(business=business, name="Main", code="main")
        owner_user = User.objects.create_user(
            email="concurrent-staff-owner@example.com",
            password="strong-owner-password-284",
            full_name="Owner",
        )
        owner = BusinessMembership.objects.create(
            business=business,
            user=owner_user,
            assigned_branch=branch,
            role=MembershipRole.OWNER,
        )
        submission = create_staff_invitation(
            actor=owner,
            email="concurrent-cashier@example.com",
            full_name="Cashier",
            intended_role=MembershipRole.CASHIER,
            assigned_branch=branch,
            owner_note="",
        )
        barrier = Barrier(2)
        successes: Queue[str] = Queue()
        errors: Queue[BaseException] = Queue()

        def accept() -> None:
            connections.close_all()
            try:
                barrier.wait()
                result = accept_staff_invitation(
                    invitation_id=submission.invitation.id,
                    raw_token=submission.raw_token,
                    password="strong-cashier-password-284",
                )
                successes.put(str(result.membership.id))
            except BaseException as error:
                errors.put(error)
            finally:
                connections.close_all()

        threads = [Thread(target=accept), Thread(target=accept)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(successes.qsize(), 1)
        self.assertEqual(errors.qsize(), 1)
        self.assertIsInstance(errors.get(), ValidationError)
        submission.invitation.refresh_from_db()
        self.assertEqual(submission.invitation.status, StaffInvitationStatus.ACCEPTED)
        self.assertEqual(
            BusinessMembership.objects.filter(business=business).count(),
            2,
        )
