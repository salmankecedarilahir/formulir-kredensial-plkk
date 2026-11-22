import hashlib
import io
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader

from apps.faskes.models import Wilayah
from apps.kredensial.models import IdentitasPLKK, Kredensial, StatusKredensial
from apps.monitoring import ekspor_data
from apps.monitoring.models import DraftDihapus, KuotaInventarisEkspor, LogEksporMonitoring
from apps.plkb.models import KredensialPLKB
from apps.pratama.models import FormulirPratama
from apps.sarpras.models import AspekSarpras

from .base import DataMonitoring, akun, masuk


@override_settings(MONITORING_EKSPOR_AKTIF=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SemuaFormulirTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        for i in range(9):
            Wilayah.objects.create(nama=f"Kanwil Uji {i}")
        cls.user = akun("plkkmonitor")
        cls.izin = Permission.objects.get(content_type__app_label="monitoring", codename="ekspor_nasional")
        cls.user.user_permissions.add(cls.izin)
        cls.draft = cls.rs(cls.rs_1)
        Kredensial.objects.filter(pk=cls.draft.pk).update(created_at=ekspor_data.BATAS_OPERASIONAL - timedelta(days=2))
        IdentitasPLKK.objects.create(kredensial=cls.draft, alamat="Baris <awal> & teks\n" + "lanjutan:\n" * 250 + "UJUNG ALAMAT")
        AspekSarpras.objects.create(kredensial=cls.draft, nilai_aspek_b=19)
        for versi, status in enumerate(StatusKredensial.values[1:], 2):
            cls.rs(cls.rs_1, versi=versi, status=status)
        cls.pr = cls.pratama(cls.klinik)
        FormulirPratama.objects.create(kredensial=cls.pr, identitas={"alamat": "Alamat Pratama Uji"},
                                       jawaban={"A20": "tidak", "jawaban_lama": {"panjang": "Isi Pratama Uji"}})
        cls.fb = cls.faskes_baru(cls.baru)
        cls.pl = cls.plkb(cls.w_a, cls.k_b1, "PLKB Cabang Salah Uji", revisi=1)
        KredensialPLKB.objects.filter(pk=cls.pl.pk).update(identitas={"alamat": "Alamat PLKB Uji"}, jawaban={"B35": "C35"})
        DraftDihapus.objects.create(kredensial=cls.rs(cls.rs_2))
        cls.rs(cls.demo)

    def setUp(self):
        masuk(self.client, username=self.user.username)

    def mulai(self):
        return self.client.post(reverse("monitoring:ekspor_semua_mulai"), {
            "status": "COMPLETED", "sertakan_pra_operasional": "off", "dihapus": "on", "lampiran": "off",
        })

    def test_semua_tanggal_status_jenis_salinan_pdf_dan_data_sumber_tetap(self):
        halaman = self.client.get(reverse("monitoring:ekspor_semua"))
        self.assertContains(halaman, "Download Semua Formulir (ZIP)")
        self.assertEqual(halaman.context["ringkasan"], {
            "jumlah": 8, "kanwil": 11, "kantor": 2, "lampiran": 0,
            "belum_terpetakan": 1, "dihapus": 1, "multi": True,
        })
        before = [list(qs.values()) for qs in (Kredensial.objects.all(), IdentitasPLKK.objects.all(),
                                              AspekSarpras.objects.all(), KredensialPLKB.objects.all(),
                                              FormulirPratama.objects.all())]
        job = self.mulai().json()
        self.assertEqual(job["jumlah"], 8)
        self.assertEqual(job["cakupan"]["dihapus"], 1)
        self.assertEqual(len(job["cakupan"]["kanwil"]), 11)
        self.assertEqual(job["cakupan"]["belum_terpetakan"], 1)
        self.assertTrue(job["filter"]["sertakan_pra_operasional"])
        self.assertGreater(len(job["bagian"]), 1)
        rows = [m for b in job["bagian"] for m in self.client.get(b["url"]).json()["anggota"]]
        self.assertEqual({m["status"] for m in rows}, set(StatusKredensial.values))
        self.assertEqual({m["kategori"] for m in rows}, {"RS", "PRATAMA", "FASKES_BARU", "PLKB"})
        texts = {}
        for m in rows:
            r = self.client.get(m["url"])
            self.assertEqual(r.status_code, 200, r.content[:100])
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertIn("no-store", r["Cache-Control"])
            self.assertEqual(r["X-Ekspor-SHA256"], hashlib.sha256(r.content).hexdigest())
            self.assertEqual(r["X-Ekspor-Status"], m["status"])
            pages = PdfReader(io.BytesIO(r.content)).pages
            texts[m["id"]] = "\n".join(p.extract_text() for p in pages)
            self.assertIn("SALINAN ISIAN — BELUM DIVERIFIKASI", texts[m["id"]])
            self.assertIn(m["nama"], texts[m["id"]])
            self.assertIn("Belum diisi", texts[m["id"]])
        draft = texts[str(self.draft.pk)]
        self.assertIn("Baris <awal> & teks", draft)
        self.assertIn("UJUNG ALAMAT", draft)
        self.assertEqual(draft.count("lanjutan:"), 250)
        self.assertIn("Aspek Sarana dan Prasarana", draft)
        self.assertIn("Alamat Pratama Uji", texts[str(self.pr.pk)])
        self.assertIn("Isi Pratama Uji", texts[str(self.pr.pk)])
        self.assertIn("Alamat PLKB Uji", texts[str(self.pl.pk)])
        self.assertIn("Belum terpetakan", texts[str(self.pl.pk)])
        self.assertIn("1 - 3", texts[str(self.pl.pk)])
        self.assertEqual(before, [list(qs.values()) for qs in (
            Kredensial.objects.all(), IdentitasPLKK.objects.all(), AspekSarpras.objects.all(),
            KredensialPLKB.objects.all(), FormulirPratama.objects.all())])
        self.assertEqual(LogEksporMonitoring.objects.filter(aksi="SALINAN_PDF", hasil="TERSEDIA").count(), 8)
        self.assertGreater(KuotaInventarisEkspor.objects.get(ekspor_id=job["id"]).byte, 0)

    def test_pdf_kembali_memeriksa_sesi_izin_dan_relasi_cabang(self):
        job = self.mulai().json()
        rows = [m for b in job["bagian"] for m in self.client.get(b["url"]).json()["anggota"]]
        endpoint = next(m["url"] for m in rows if m["id"] == str(self.draft.pk))
        klien_lain = Client()
        masuk(klien_lain, username=self.user.username)
        self.assertEqual(klien_lain.get(endpoint).status_code, 404)
        self.assertEqual(self.client.head(endpoint).status_code, 404)
        with patch("apps.monitoring.ekspor_views.batas_global.ambil", return_value=None):
            self.assertEqual(self.client.get(endpoint).status_code, 429)
        with self.settings(PLKK_MAINTENANCE_MODE=True):
            self.assertEqual(Client().get(endpoint).status_code, 503)
            self.assertEqual(self.client.get(endpoint).status_code, 200)
            other = akun("monitor-lain-uji")
            other.user_permissions.add(self.izin)
            klien_lain.force_login(other)
            self.assertEqual(klien_lain.get(endpoint).status_code, 503)
        self.rs_1.kantor = self.k_a2
        self.rs_1.save(update_fields=["kantor"])
        self.assertEqual(self.client.get(endpoint).status_code, 404)
        self.user.user_permissions.remove(self.izin)
        self.assertEqual(self.client.get(endpoint).status_code, 403)

    @override_settings(PLKK_MAINTENANCE_MODE=True)
    def test_maintenance_post_memerlukan_csrf_dan_izin(self):
        start = reverse("monitoring:ekspor_semua_mulai")
        self.assertEqual(Client().post(start).status_code, 503)
        guarded = Client(enforce_csrf_checks=True)
        guarded.force_login(self.user)
        # Use the actual maintenance login to initialize the expiry fields.
        guarded.logout()
        login = reverse("pemeliharaan:masuk")
        guarded.get(login)
        from .base import SANDI_UJI

        token = guarded.cookies["csrftoken"].value
        self.assertEqual(guarded.post(login, {"username": self.user.username, "password": SANDI_UJI},
                                      HTTP_X_CSRFTOKEN=token).status_code, 302)
        self.assertEqual(guarded.post(start).status_code, 403)
        token = guarded.cookies["csrftoken"].value
        self.assertEqual(guarded.post(start, HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.user.user_permissions.remove(self.izin)
        self.assertEqual(guarded.post(start, HTTP_X_CSRFTOKEN=token).status_code, 403)
        self.assertEqual(guarded.post("/api/autosave/", HTTP_X_CSRFTOKEN=token).status_code, 503)
