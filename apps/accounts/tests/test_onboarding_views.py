import re
import smtplib
from unittest.mock import patch
from urllib.parse import urlparse

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import OwnerRegistration, StaffInvitation, User
from apps.businesses.models import Branch, Business, BusinessMembership, MembershipRole


@override_settings(
    SELF_SERVICE_SIGNUP_ENABLED=True,
    PUBLIC_SITE_ORIGIN="https://retail.example.test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class OwnerRegistrationViewTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        mail.outbox = []
        self.payload = {
            "full_name": "Browser Owner",
            "email": "browser-owner@example.com",
            "business_name": "Browser Fashion",
            "branch_name": "Main Branch",
            "password1": "strong-browser-password-284",
            "password2": "strong-browser-password-284",
            "terms_accepted": "on",
        }

    def verification_path(self) -> str:
        match = re.search(
            r"https://retail\.example\.test(\S+)",
            str(mail.outbox[-1].body),
        )
        assert match is not None
        return urlparse(match.group(0)).path

    def test_owner_registration_verification_browser_journey(self) -> None:
        response = self.client.post(
            reverse("accounts:owner-registration"),
            self.payload,
        )

        self.assertEqual(response.status_code, 202)
        self.assertContains(
            response,
            "We have sent an email to this address.",
            status_code=202,
        )
        self.assertEqual(len(mail.outbox), 1)
        registration = OwnerRegistration.objects.get()
        self.assertFalse(registration.user.is_active)
        verification_path = self.verification_path()

        verification_page = self.client.get(verification_path)
        self.assertEqual(verification_page.status_code, 200)
        self.assertEqual(verification_page["Cache-Control"], "private, no-store")
        self.assertEqual(verification_page["Referrer-Policy"], "origin")
        completed = self.client.post(verification_path)

        self.assertRedirects(completed, reverse("dashboard"))
        registration.refresh_from_db()
        self.assertTrue(registration.user.is_active)
        self.assertEqual(
            registration.user.business_memberships.get().role,
            MembershipRole.OWNER,
        )

    def test_registration_response_does_not_enumerate_existing_account(self) -> None:
        User.objects.create_user(
            email=self.payload["email"],
            password="existing-password-284",
            full_name="Existing",
        )

        response = self.client.post(
            reverse("accounts:owner-registration"),
            self.payload,
        )

        self.assertEqual(response.status_code, 202)
        self.assertContains(
            response,
            "We have sent an email to this address.",
            status_code=202,
        )
        self.assertEqual(len(mail.outbox), 1)
        notice = mail.outbox[0]
        self.assertEqual(notice.to, [self.payload["email"]])
        self.assertEqual(notice.subject, "You already have an Ife account")
        self.assertIn("https://retail.example.test/account/password/reset/", str(notice.body))
        self.assertNotIn("/register/verify/", str(notice.body))
        self.assertEqual(OwnerRegistration.objects.count(), 0)

    def test_registration_on_signed_in_device_requires_sign_out(self) -> None:
        user = User.objects.create_user(
            email="signed-in@example.com",
            password="existing-password-284",
            full_name="Current Owner",
        )
        self.client.force_login(user)

        page = self.client.get(reverse("accounts:owner-registration"))

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "This device is still signed in as Current Owner.")
        self.assertNotContains(page, "Create your business account")

    @override_settings(SELF_SERVICE_SIGNUP_ENABLED=False)
    def test_registration_route_is_unavailable_when_disabled(self) -> None:
        response = self.client.get(reverse("accounts:owner-registration"))

        self.assertEqual(response.status_code, 404)

    def test_email_failure_keeps_recoverable_registration_and_generic_response(self) -> None:
        with patch(
            "apps.accounts.views.send_owner_verification_email",
            side_effect=smtplib.SMTPException("delivery unavailable"),
        ):
            response = self.client.post(
                reverse("accounts:owner-registration"),
                self.payload,
            )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(OwnerRegistration.objects.count(), 1)
        self.assertContains(
            response,
            "We have sent an email to this address.",
            status_code=202,
        )

    @override_settings(PUBLIC_SITE_ORIGIN="invalid-origin")
    def test_invalid_public_origin_keeps_recoverable_registration(self) -> None:
        response = self.client.post(
            reverse("accounts:owner-registration"),
            self.payload,
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(OwnerRegistration.objects.count(), 1)
        self.assertContains(
            response,
            "We have sent an email to this address.",
            status_code=202,
        )

    @override_settings(
        ONBOARDING_PUBLIC_RATE_LIMIT=1,
        ONBOARDING_PUBLIC_RATE_LIMIT_WINDOW_SECONDS=300,
    )
    def test_registration_network_rate_limit(self) -> None:
        first = self.client.post(reverse("accounts:owner-registration"), self.payload)
        second_payload = {**self.payload, "email": "another@example.com"}
        second = self.client.post(
            reverse("accounts:owner-registration"),
            second_payload,
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 429)


@override_settings(
    PUBLIC_SITE_ORIGIN="https://retail.example.test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class StaffAccessViewTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        mail.outbox = []
        self.business = Business.objects.create(name="Staff Shop", slug="staff-shop")
        self.branch = Branch.objects.create(
            business=self.business,
            name="Main",
            code="main",
        )
        self.owner_user = User.objects.create_user(
            email="staff-owner@example.com",
            password="strong-owner-password-284",
            full_name="Owner",
        )
        self.owner = BusinessMembership.objects.create(
            business=self.business,
            user=self.owner_user,
            assigned_branch=self.branch,
            role=MembershipRole.OWNER,
        )
        self.manager_user = User.objects.create_user(
            email="staff-manager@example.com",
            password="strong-manager-password-284",
            full_name="Manager",
        )
        self.manager = BusinessMembership.objects.create(
            business=self.business,
            user=self.manager_user,
            assigned_branch=None,
            role=MembershipRole.MANAGER,
        )

    def acceptance_path(self) -> str:
        match = re.search(
            r"https://retail\.example\.test(\S+)",
            str(mail.outbox[-1].body),
        )
        assert match is not None
        return urlparse(match.group(0)).path

    def test_invitation_link_on_owner_device_requires_sign_out(self) -> None:
        self.client.force_login(self.owner_user)
        self.client.post(
            reverse("accounts:staff-invitation-create"),
            {
                "full_name": "Cashier Two",
                "email": "cashier-two@example.com",
                "role": MembershipRole.CASHIER,
                "assigned_branch": self.branch.id,
                "owner_note": "",
            },
        )
        acceptance_path = self.acceptance_path()

        page = self.client.get(acceptance_path)

        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["Cache-Control"], "private, no-store")
        self.assertContains(page, "Sign out first")
        self.assertContains(page, "This device is still signed in as Owner.")
        self.assertNotContains(page, "Choose password and join")
        self.assertEqual(StaffInvitation.objects.get().created_membership, None)

        signed_out = self.client.post(reverse("logout"), {"next": acceptance_path})

        self.assertRedirects(signed_out, acceptance_path, fetch_redirect_response=False)
        join_page = self.client.get(acceptance_path)
        self.assertContains(join_page, "Choose password and join")

    def test_signed_in_owner_sees_who_is_signed_in(self) -> None:
        self.client.force_login(self.owner_user)

        dashboard = self.client.get(reverse("dashboard"))
        login_page = self.client.get(reverse("login"))

        self.assertContains(dashboard, "Signed in as Owner (Owner)")
        self.assertContains(login_page, "This device is still signed in as Owner.")

    def test_owner_invites_cashier_and_cashier_accepts(self) -> None:
        self.client.force_login(self.owner_user)
        form_page = self.client.get(reverse("accounts:staff-invitation-create"))
        self.assertEqual(form_page["Referrer-Policy"], "same-origin")
        response = self.client.post(
            reverse("accounts:staff-invitation-create"),
            {
                "full_name": "Cashier One",
                "email": "cashier-one@example.com",
                "role": MembershipRole.CASHIER,
                "assigned_branch": self.branch.id,
                "owner_note": "Front till",
            },
        )

        self.assertRedirects(response, reverse("accounts:staff-access-list"))
        self.assertEqual(len(mail.outbox), 1)
        invitation = StaffInvitation.objects.get()
        acceptance_path = self.acceptance_path()
        self.client.logout()

        page = self.client.get(acceptance_path)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["Cache-Control"], "private, no-store")
        self.assertEqual(page["Referrer-Policy"], "origin")
        accepted = self.client.post(
            acceptance_path,
            {
                "password1": "strong-cashier-password-284",
                "password2": "strong-cashier-password-284",
            },
        )

        self.assertRedirects(accepted, reverse("dashboard"))
        invitation.refresh_from_db()
        assert invitation.created_membership is not None
        self.assertEqual(invitation.created_membership.role, MembershipRole.CASHIER)
        self.assertEqual(invitation.created_membership.assigned_branch, self.branch)

    @override_settings(PUBLIC_SITE_ORIGIN="invalid-origin")
    def test_invalid_public_origin_keeps_recoverable_invitation(self) -> None:
        self.client.force_login(self.owner_user)

        response = self.client.post(
            reverse("accounts:staff-invitation-create"),
            {
                "full_name": "Cashier Origin",
                "email": "cashier-origin@example.com",
                "role": MembershipRole.CASHIER,
                "assigned_branch": self.branch.id,
                "owner_note": "",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(StaffInvitation.objects.count(), 1)
        self.assertContains(
            response,
            "The invitation was recorded, but email delivery failed.",
        )

    @override_settings(PUBLIC_SITE_ORIGIN="invalid-origin")
    def test_invalid_public_origin_keeps_recoverable_resent_invitation(self) -> None:
        self.client.force_login(self.owner_user)
        self.client.post(
            reverse("accounts:staff-invitation-create"),
            {
                "full_name": "Cashier Resend",
                "email": "cashier-resend@example.com",
                "role": MembershipRole.CASHIER,
                "assigned_branch": self.branch.id,
                "owner_note": "",
            },
        )
        invitation = StaffInvitation.objects.get()
        original_digest = invitation.token_digest

        response = self.client.post(
            reverse(
                "accounts:staff-invitation-resend",
                args=(invitation.id,),
            ),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        invitation.refresh_from_db()
        self.assertNotEqual(invitation.token_digest, original_digest)
        self.assertContains(
            response,
            "Email delivery failed. The previous link is invalid.",
        )

    def test_manager_cannot_open_staff_management(self) -> None:
        self.client.force_login(self.manager_user)

        response = self.client.get(reverse("accounts:staff-access-list"))

        self.assertEqual(response.status_code, 403)

    def test_owner_cannot_manage_membership_from_other_business(self) -> None:
        other_business = Business.objects.create(name="Other", slug="other-staff")
        other_user = User.objects.create_user(
            email="other-staff@example.com",
            password="strong-other-password-284",
            full_name="Other",
        )
        other_membership = BusinessMembership.objects.create(
            business=other_business,
            user=other_user,
            role=MembershipRole.MANAGER,
        )
        self.client.force_login(self.owner_user)

        response = self.client.get(
            reverse(
                "accounts:staff-membership-update",
                args=(other_membership.id,),
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_owner_updates_role_branch_and_active_status(self) -> None:
        self.client.force_login(self.owner_user)

        response = self.client.post(
            reverse("accounts:staff-membership-update", args=(self.manager.id,)),
            {
                "role": MembershipRole.CASHIER,
                "assigned_branch": self.branch.id,
                "reason": "Move to till",
            },
        )

        self.assertRedirects(response, reverse("accounts:staff-access-list"))
        self.manager.refresh_from_db()
        self.assertEqual(self.manager.role, MembershipRole.CASHIER)
        self.assertEqual(self.manager.assigned_branch, self.branch)
        self.assertFalse(self.manager.is_active)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PUBLIC_SITE_ORIGIN="https://retail.example.test",
)
class PasswordRecoveryViewTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        mail.outbox = []
        self.user = User.objects.create_user(
            email="recover@example.com",
            password="old-strong-password-284",
            full_name="Recover User",
        )

    def test_password_reset_is_generic_and_single_use(self) -> None:
        existing = self.client.post(
            reverse("accounts:password-reset"),
            {"email": self.user.email},
        )
        existing_body = existing.content
        self.assertRedirects(existing, reverse("accounts:password-reset-done"))
        self.assertEqual(len(mail.outbox), 1)

        missing = self.client.post(
            reverse("accounts:password-reset"),
            {"email": "missing@example.com"},
        )
        self.assertRedirects(missing, reverse("accounts:password-reset-done"))
        self.assertEqual(existing_body, missing.content)
        self.assertEqual(len(mail.outbox), 1)

        match = re.search(r"https://retail\.example\.test(\S+)", str(mail.outbox[0].body))
        assert match is not None
        first_path = urlparse(match.group(0)).path
        redirect_response = self.client.get(first_path)
        self.assertEqual(redirect_response.status_code, 302)
        self.assertEqual(redirect_response["Cache-Control"], "private, no-store")
        self.assertEqual(redirect_response["Referrer-Policy"], "origin")
        reset_path = redirect_response["Location"]
        reset_page = self.client.get(reset_path)
        self.assertEqual(reset_page["Cache-Control"], "private, no-store")
        self.assertEqual(reset_page["Referrer-Policy"], "origin")
        completed = self.client.post(
            reset_path,
            {
                "new_password1": "new-strong-password-284",
                "new_password2": "new-strong-password-284",
            },
        )
        self.assertRedirects(
            completed,
            reverse("accounts:password-reset-complete"),
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("new-strong-password-284"))

        replay = self.client.get(first_path)
        self.assertContains(
            replay,
            "unavailable or has already been used",
            status_code=200,
        )

    def test_authenticated_user_can_change_password(self) -> None:
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("accounts:password-change"),
            {
                "old_password": "old-strong-password-284",
                "new_password1": "changed-strong-password-284",
                "new_password2": "changed-strong-password-284",
            },
        )

        self.assertRedirects(response, reverse("accounts:password-change-done"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("changed-strong-password-284"))

    def test_password_reset_rolls_back_when_lifecycle_evidence_fails(self) -> None:
        self.client.post(
            reverse("accounts:password-reset"),
            {"email": self.user.email},
        )
        match = re.search(r"https://retail\.example\.test(\S+)", str(mail.outbox[0].body))
        assert match is not None
        first_path = urlparse(match.group(0)).path
        reset_path = self.client.get(first_path)["Location"]

        with (
            patch(
                "apps.accounts.views.record_password_reset",
                side_effect=RuntimeError("evidence unavailable"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.client.post(
                reset_path,
                {
                    "new_password1": "new-strong-password-284",
                    "new_password2": "new-strong-password-284",
                },
            )

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("old-strong-password-284"))
