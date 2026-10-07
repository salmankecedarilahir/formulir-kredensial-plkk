from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class AutentikasiAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("admin", password="rahasia-123", is_staff=True)
        cls.bukan_admin = User.objects.create_user("biasa", password="rahasia-123", is_staff=False)

    def test_halaman_login_bisa_dibuka_tanpa_login(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Masuk")

    def test_halaman_lain_mengarah_ke_login_jika_belum_login(self):
        for url in [reverse("kredensial:dashboard"), reverse("kredensial:baru")]:
            response = self.client.get(url)
            self.assertRedirects(response, f"{reverse('accounts:login')}?next={url}", fetch_redirect_response=False)

    def test_admin_dapat_login_dan_diarahkan_ke_dashboard(self):
        response = self.client.post(
            reverse("accounts:login"), {"username": "admin", "password": "rahasia-123"}
        )
        self.assertRedirects(response, reverse("kredensial:dashboard"))

    def test_user_non_admin_tidak_dapat_login(self):
        response = self.client.post(
            reverse("accounts:login"), {"username": "biasa", "password": "rahasia-123"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["form"].is_valid())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sesi_user_non_admin_dikeluarkan(self):
        self.client.force_login(self.bukan_admin)
        response = self.client.get(reverse("kredensial:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("accounts:login")))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)
