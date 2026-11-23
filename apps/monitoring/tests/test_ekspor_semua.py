import hashlib
import io
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from apps.documents.models import Dokumen
from apps.faskes.models import Wilayah
from apps.kredensial.models import IdentitasPLKK, Kredensial, StatusKredensial
from apps.monitoring import ekspor_data, ekspor_views
from apps.monitoring.models import DraftDihapus, EksporMonitoring, KuotaInventarisEkspor, LogEksporMonitoring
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
        cutoff = ekspor_data.BATAS_OPERASIONAL
        with patch("django.utils.timezone.now", return_value=cutoff - timedelta(minutes=1)):
            cls.lama = cls.rs(cls.rs_1)
            cls.pl_lama = cls.plkb(cls.w_a, cls.k_a2, "PLKB Lama Uji")
            DraftDihapus.objects.create(kredensial=cls.rs(cls.rs_2))
        with patch("django.utils.timezone.now", return_value=cutoff):
            cls.draft = cls.rs(cls.rs_1, versi=2)
        with patch("django.utils.timezone.now", return_value=cutoff + timedelta(minutes=1)):
            cls.lama.save(update_fields=["updated_at"])
            IdentitasPLKK.objects.create(kredensial=cls.draft, alamat="Baris <awal> & teks\n" + "lanjutan:\n" * 250 + "UJUNG ALAMAT")
            AspekSarpras.objects.create(kredensial=cls.draft, nilai_aspek_b=19)
            for versi, status in enumerate(StatusKredensial.values[1:], 3):
                cls.rs(cls.rs_1, versi=versi, status=status)
            cls.pr = cls.pratama(cls.klinik)
            FormulirPratama.objects.create(kredensial=cls.pr, identitas={"alamat": "Alamat Pratama Uji"},
                                           jawaban={"A20": "tidak", "jawaban_lama": {"panjang": "Isi Pratama Uji"}})
            cls.fb = cls.faskes_baru(cls.baru)
            cls.pl = cls.plkb(cls.w_a, cls.k_b1, "PLKB Cabang Salah Uji", revisi=1)
            KredensialPLKB.objects.filter(pk=cls.pl.pk).update(identitas={"alamat": "Alamat PLKB Uji"}, jawaban={"B35": "C35"})
            DraftDihapus.objects.create(kredensial=cls.rs(cls.rs_2, versi=2))
            cls.rs(cls.demo)
        for obj, suffix in ((cls.lama, "a"), (cls.draft, "b")):
            Dokumen.objects.create(kredensial=obj, jenis="SIP", nama_file_asli=f"uji-{suffix}.pdf", tipe_file="PDF",
                                   file=f"legalitas/sip/{suffix * 32}.pdf", ukuran_byte=256, sha256=suffix * 64)

    def setUp(self):
        masuk(self.client, username=self.user.username)

    def mulai(self):
        return self.client.post(reverse("monitoring:ekspor_semua_mulai"), {
            "status": "COMPLETED", "sertakan_pra_operasional": "on", "dihapus": "on", "lampiran": "off",
        })

    def test_sejak_cutoff_semua_status_jenis_salinan_pdf_dan_data_sumber_tetap(self):
        halaman = self.client.get(reverse("monitoring:ekspor_semua"))
        self.assertContains(halaman, "Download Semua Formulir (ZIP)")
        self.assertContains(halaman, "Pengajuan mulai 11 November 2026 (00.00 WIB)")
        self.assertNotContains(halaman, "sertakan_pra_operasional")
        self.assertEqual(halaman.context["ringkasan"], {
            "jumlah": 8, "kanwil": 11, "kantor": 2, "lampiran": 1,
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
        self.assertFalse(job["filter"]["sertakan_pra_operasional"])
        self.assertEqual(job["pra_operasional"]["jumlah"], 2)
        self.assertEqual(job["jumlah_file"], 1)
        self.assertGreater(len(job["bagian"]), 1)
        parts = [self.client.get(b["url"]).json() for b in job["bagian"]]
        rows = [m for part in parts for m in part["anggota"]]
        self.assertEqual({f["anggota"]["id"] for part in parts for f in part["lampiran"]}, {str(self.draft.pk)})
        ids = {m["id"] for m in rows}
        self.assertNotIn(str(self.lama.pk), ids)
        self.assertNotIn(str(self.pl_lama.pk), ids)
        self.assertIn(str(self.draft.pk), ids)
        self.assertIn(str(self.pr.pk), ids)
        self.assertEqual(self.lama.created_at, ekspor_data.BATAS_OPERASIONAL - timedelta(minutes=1))
        self.assertEqual(self.lama.updated_at, ekspor_data.BATAS_OPERASIONAL + timedelta(minutes=1))
        self.assertEqual(self.draft.created_at, ekspor_data.BATAS_OPERASIONAL)
        self.assertEqual(self.pr.created_at, ekspor_data.BATAS_OPERASIONAL + timedelta(minutes=1))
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

    def test_job_semua_tanggal_lama_dan_referensi_pra_operasional_ditolak(self):
        legacy = self.client.post(reverse("monitoring:ekspor_mulai"), {
            "sumber": "KREDENSIAL", "objek_id": self.lama.pk, "lampiran": "on", "sertakan_pra_operasional": "on",
        }).json()
        part_url = legacy["bagian"][0]["url"]
        part = self.client.get(part_url).json()
        pdf_url = part["anggota"][0]["url"]
        file_url = part["lampiran"][0]["url"]
        self.assertEqual(self.client.get(pdf_url).status_code, 200)  # Old filtered export still allows deliberate opt-in.
        job = EksporMonitoring.objects.get(pk=legacy["id"])
        job.filter["salinan_pdf"] = True
        job.save(update_fields=["filter"])
        for url in (part_url, pdf_url, file_url):
            self.assertEqual(self.client.get(url + "&sertakan_pra_operasional=on").status_code, 404)
        job.filter["sertakan_pra_operasional"] = False
        job.save(update_fields=["filter"])
        self.assertIsNone(self.client.get(part_url).json()["anggota"][0]["url"])
        self.assertEqual(self.client.get(pdf_url).status_code, 404)
        self.assertEqual(self.client.get(file_url).status_code, 404)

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

    def _klik(self, klien=None):
        # Spread clicks beyond the 15-second burst limit; that limit is tested separately.
        LogEksporMonitoring.objects.filter(aksi="PERMOHONAN").update(waktu=timezone.now() - timedelta(minutes=1))
        return (klien or self.client).post(reverse("monitoring:ekspor_semua_mulai"))

    def test_klik_berulang_dan_masuk_ulang_tidak_mengunci_akun(self):
        # Production 23 Nov 2026: repeated clicks/re-logins left 8 live inventories and every later click got HTTP 429
        # BATAS_INVENTARIS_AKTIF ("Unduhan belum bisa disiapkan") until the 2-hour TTL ran out.
        pertama = self._klik().json()
        bagian_lama = pertama["bagian"][0]["url"]
        self.assertEqual(self.client.get(bagian_lama).status_code, 200)
        kedua = self._klik()
        self.assertEqual(kedua.status_code, 200)
        # Same session: the superseded inventory stops serving data, so an old tab cannot compete for the stream slot.
        self.assertEqual(self.client.get(bagian_lama).status_code, 404)
        self.assertEqual(self.client.get(kedua.json()["bagian"][0]["url"]).status_code, 200)
        for i in range(ekspor_views.MAX_INVENTARIS_AKTIF + 3):
            if i % 3 == 0:  # a new login rotates the session; inventories of the old session can never be used again
                self.client = Client()
                masuk(self.client, username=self.user.username)
            r = self._klik()
            self.assertEqual(r.status_code, 200, r.content[:200])
        aktif = EksporMonitoring.objects.filter(akun=self.user, berakhir__gt=timezone.now())
        self.assertEqual(aktif.count(), 1)
        self.assertEqual(str(aktif.get().pk), r.json()["id"])
        self.assertEqual(LogEksporMonitoring.objects.filter(aksi="INVENTARIS", hasil="DIGANTIKAN").count(),
                         ekspor_views.MAX_INVENTARIS_AKTIF + 4)

    def test_inventaris_aktif_lain_tetap_dibatasi_dengan_waktu_tersedia(self):
        lain = self.client.post(reverse("monitoring:ekspor_mulai"), {"lampiran": "on"})
        self.assertEqual(lain.status_code, 200)
        EksporMonitoring.objects.filter(pk=lain.json()["id"]).update(berakhir=timezone.now() + timedelta(minutes=30))
        job = EksporMonitoring.objects.get(pk=lain.json()["id"])
        for _ in range(ekspor_views.MAX_INVENTARIS_AKTIF - 1):
            job.pk = None
            job.id = uuid.uuid4()
            job.berakhir = timezone.now() + timedelta(hours=1)
            job.save(force_insert=True)
        r = self._klik()
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["galat"], "BATAS_INVENTARIS_AKTIF")
        self.assertLessEqual(int(r["Retry-After"]), 30 * 60)
        self.assertIn("tersedia_setelah", r.json())
        # Filtered exports are never superseded by the simple download.
        self.assertEqual(EksporMonitoring.objects.filter(berakhir__gt=timezone.now()).count(), ekspor_views.MAX_INVENTARIS_AKTIF)

    def test_sibuk_memberi_retry_after_dan_laporan_unduhan_diserahkan(self):
        with patch("apps.monitoring.ekspor_views._klaim", return_value=None):
            r = self._klik()
        self.assertEqual((r.status_code, r.json()["galat"], r["Retry-After"]), (429, "EKSPOR_SEDANG_BERJALAN", "2"))
        for _ in range(6):
            LogEksporMonitoring.objects.create(akun_id=self.user.pk, aksi="PERMOHONAN", hasil="DIMINTA")
        r = self.client.post(reverse("monitoring:ekspor_semua_mulai"))
        self.assertEqual((r.status_code, r.json()["galat"], r["Retry-After"]), (429, "TERLALU_BANYAK_INVENTARIS", "15"))
        job = self._klik().json()
        lapor = reverse("monitoring:ekspor_lapor")
        dasar = {"job": job["id"], "bagian": 1, "jawaban_gagal": 1, "file_gagal": 1}
        for hasil, unduhan, status in (("LENGKAP", "DISERAHKAN", 200), ("LENGKAP", "", 200), ("LENGKAP", "TERSIMPAN", 400),
                                       ("GAGAL", "DISERAHKAN", 400)):
            r = self.client.post(lapor, {**dasar, "hasil": hasil, "unduhan": unduhan})
            self.assertEqual(r.status_code, status, (hasil, unduhan))
        log = LogEksporMonitoring.objects.filter(aksi="HASIL_BROWSER").order_by("pk")
        self.assertEqual([row.rincian.get("unduhan") for row in log], ["DISERAHKAN", None])

    def test_halaman_unduhan_standar_tanpa_pemilih_folder(self):
        halaman = self.client.get(reverse("monitoring:ekspor_semua"))
        self.assertContains(halaman, 'id="ekspor-lanjut"')
        self.assertContains(halaman, "Lanjutkan Unduhan")
        self.assertContains(halaman, "FORMULIR-PLKK-BAGIAN-001.zip")
        self.assertNotContains(halaman, "data-multi")
        from django.conf import settings

        script = (settings.BASE_DIR / "static/js/monitoring-ekspor.js").read_text(encoding="utf-8")
        self.assertNotIn("showDirectoryPicker", script)
        self.assertNotIn("getFileHandle", script)
        self.assertIn("link.download = filename", script)
