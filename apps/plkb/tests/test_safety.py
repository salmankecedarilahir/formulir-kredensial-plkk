from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.plkb.models import KredensialPLKB
from .test_workflow import PlkbBase


class ExtraSafetyTests(PlkbBase):
    def test_client_cannot_supply_score_or_override_owner_or_form_type(self):
        record = self.draft()
        data = self.complete(record)
        data.update(score="999", total="999", jenis_formulir="RS", pemilik_browser="0" * 64, nama_kunci="forged")
        self.assertEqual(self.client.post(reverse("plkb:formulir", args=[record.pk]), data).status_code, 302)
        record.refresh_from_db()
        self.assertNotEqual(record.pemilik_browser, "0" * 64)
        result = self.client.get(reverse("plkb:hasil", args=[record.pk]))
        self.assertEqual(result.context["hasil"]["total"], 242)

    def test_draft_edit_after_complete_clears_complete_and_disables_pdf(self):
        record = self.draft()
        self.client.post(reverse("plkb:formulir", args=[record.pk]), self.complete(record))
        self.client.post(reverse("plkb:formulir", args=[record.pk]), {"aksi": "draft", "revisi": 1})
        record.refresh_from_db()
        self.assertFalse(record.selesai)
        self.assertEqual(self.client.get(reverse("plkb:pdf", args=[record.pk])).status_code, 302)

    def test_stored_complete_boolean_does_not_bypass_pdf_validation(self):
        record = self.draft()
        KredensialPLKB.objects.filter(pk=record.pk).update(selesai=True)
        self.assertEqual(self.client.get(reverse("plkb:pdf", args=[record.pk])).status_code, 302)

    def test_escaping_in_results_and_pdf(self):
        record = self.draft()
        data = self.complete(record)
        data["alamat"] = '<script>alert("x")</script> & Alamat'
        self.client.post(reverse("plkb:formulir", args=[record.pk]), data)
        result = self.client.get(reverse("plkb:hasil", args=[record.pk]))
        self.assertNotContains(result, '<script>alert("x")</script>')
        self.assertContains(result, "&lt;script&gt;")
        self.assertEqual(self.client.get(reverse("plkb:pdf", args=[record.pk])).status_code, 200)

    def test_dashboard_paginates_only_owned_plkb(self):
        record = self.draft()
        for n in range(26):
            KredensialPLKB.objects.create(nama=f"PLKB pagination {n}", wilayah=self.w, kantor=self.k, periode=2026,
                                         pemilik_browser=record.pemilik_browser)
        response = self.client.get(reverse("kredensial:dashboard"), {"plkb_page": 2})
        self.assertEqual(response.context["plkb_halaman"].paginator.count, 27)
        self.assertEqual(len(response.context["plkb_halaman"]), 2)
        self.assertEqual(response.context["jumlah_kredensial"], 27)
        self.assertEqual(self.client.get(reverse("kredensial:dashboard"), {"plkb_page": "bad"}).status_code, 200)

    @override_settings(AUTH_WAJIB=True)
    def test_existing_login_policy_still_guards_plkb(self):
        # Future login compatibility uses the existing middleware and audit actor; no new authentication system.
        self.assertEqual(Client().get(self.url).status_code, 302)
        user = get_user_model().objects.create_user("pegawai-sintetis", email="pegawai@example.test")
        self.client.force_login(user)
        self.assertEqual(self.create().status_code, 302)
        record = KredensialPLKB.objects.get()
        self.assertEqual(record.dibuat_oleh_id, user.pk)
        self.assertIsNone(record.pemilik_browser)
        self.assertEqual(self.client.get(reverse("plkb:hasil", args=[record.pk])).status_code, 200)

    @override_settings(KREDENSIAL_PER_BROWSER_AKTIF=False)
    def test_ownership_flag_off_follows_existing_public_policy(self):
        record = self.draft()
        self.assertEqual(Client().get(reverse("plkb:hasil", args=[record.pk])).status_code, 200)


@override_settings(PLKB_AKTIF=False)
class OffBeforeMigrationTests(TestCase):
    def test_existing_dashboard_and_creation_do_not_query_plkb_table_when_off(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(reverse("kredensial:dashboard")).status_code, 200)
            self.assertEqual(self.client.get(reverse("kredensial:baru")).status_code, 200)
            self.assertEqual(self.client.get(reverse("plkb:baru")).status_code, 404)
        self.assertFalse(any("plkb_kredensialplkb" in q["sql"].lower() for q in queries))
