from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User


class RecoveryTests(TestCase):
    def test_password_required_and_one_use(self) -> None:
        user = User.objects.create_user(
            email="pilot@example.org", full_name="Test Pilot", password="Example-Only-943581!"
        )
        self.client.force_login(user)
        url = reverse("accounts:recovery-create")
        self.assertContains(self.client.post(url, {"password": "wrong"}), "Incorrect password")
        code = self.client.post(url, {"password": "Example-Only-943581!"}).context["value"]
        self.client.logout()
        use = reverse("accounts:recovery-use")
        data = {
            "email": user.email,
            "code": code,
            "new_password1": "Example-Changed-684102!",
            "new_password2": "Example-Changed-684102!",
        }
        self.assertEqual(self.client.post(use, data).status_code, 302)
        self.assertContains(self.client.post(use, data), "Invalid or expired")
        user.refresh_from_db()
        self.assertTrue(user.check_password(data["new_password1"]))
