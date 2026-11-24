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
from apps.export_pdf.models import ExportPDF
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

    def mulai(self, wilayah=None):
        # Extra filter fields are ignored: the Kanwil download always uses the fixed scope.
        return self.client.post(reverse("monitoring:ekspor_semua_mulai"), {
            "wilayah": (wilayah or self.w_a).pk,
            "status": "COMPLETED", "sertakan_pra_operasional": "on", "dihapus": "on", "lampiran": "off",
        })

    def test_sejak_cutoff_semua_status_jenis_salinan_pdf_dan_data_sumber_tetap(self):
        halaman = self.client.get(reverse("monitoring:ekspor_semua"))
        self.assertContains(halaman, "data-aksi=\"unduh\" disabled>Download ZIP</button>", count=11)
        self.assertContains(halaman, "mulai 11 November 2026 pukul 00.00 WIB")
        self.assertNotContains(halaman, "sertakan_pra_operasional")
        self.assertNotContains(halaman, self.w_demo.nama)
        kanwil = {r["id"]: r for r in halaman.context["kanwil"]}
        self.assertEqual(len(kanwil), 11)
        kolom = ("jumlah", "kantor", "kantor_berisi", "belum_terpetakan", "lampiran", "byte", "dihapus")
        self.assertEqual({k: kanwil[self.w_a.pk][k] for k in kolom},
                         {"jumlah": 6, "kantor": 2, "kantor_berisi": 1, "belum_terpetakan": 1, "lampiran": 1, "byte": 256,
                          "dihapus": 1})
        self.assertEqual({k: kanwil[self.w_b.pk][k] for k in kolom},
                         {"jumlah": 2, "kantor": 1, "kantor_berisi": 1, "belum_terpetakan": 0, "lampiran": 0, "byte": 0,
                          "dihapus": 0})
        self.assertEqual(sum(r["jumlah"] for r in kanwil.values()), 8)
        before = [list(qs.values()) for qs in (Kredensial.objects.all(), IdentitasPLKK.objects.all(),
                                              AspekSarpras.objects.all(), KredensialPLKB.objects.all(),
                                              FormulirPratama.objects.all())]
        rows = []
        for wilayah, jumlah, kantor in ((self.w_a, 6, [self.k_a1, self.k_a2]), (self.w_b, 2, [self.k_b1])):
            job = self.mulai(wilayah).json()
            self.assertEqual(job["cakupan"]["kanwil"], {"id": wilayah.pk, "nama": wilayah.nama})
            self.assertEqual([k["id"] for k in job["cakupan"]["kantor"]], [k.pk for k in kantor])
            self.assertEqual(job["jumlah"], jumlah)
            self.assertEqual(job["filter"]["wilayah"], wilayah.pk)
            self.assertFalse(job["filter"]["sertakan_pra_operasional"])
            parts = [self.client.get(b["url"]).json() for b in job["bagian"]]
            anggota = [m for part in parts for m in part["anggota"]]
            self.assertEqual({m["wilayah_id"] for m in anggota}, {wilayah.pk})
            self.assertEqual(len(anggota), jumlah)
            if wilayah == self.w_a:
                self.assertEqual(job["cakupan"]["dihapus"], 1)
                self.assertEqual(job["cakupan"]["belum_terpetakan"], 1)
                self.assertEqual(job["pra_operasional"]["jumlah"], 2)
                self.assertEqual(job["jumlah_file"], 1)
                self.assertGreater(len(job["bagian"]), 1)  # request batches; the browser writes them into one ZIP
                self.assertEqual({f["anggota"]["id"] for part in parts for f in part["lampiran"]}, {str(self.draft.pk)})
            else:
                self.assertEqual((job["cakupan"]["dihapus"], job["cakupan"]["belum_terpetakan"], job["jumlah_file"]),
                                 (0, 0, 0))
            for m in anggota:
                r = self.client.get(m["url"])
                self.assertEqual(r.status_code, 200, r.content[:100])
                m["_pdf"] = r
            rows.extend(anggota)
        ids = {m["id"] for m in rows}
        self.assertEqual(len(ids), len(rows), "no submission appears twice")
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
        texts, pdfs = {}, {}
        judul = {"RS": "Formulir Kredensial PLKK Rumah Sakit", "PRATAMA": "Formulir Kredensialing PLKK Pratama",
                 "PLKB": "Formulir Penilaian Kredensial PLKB"}
        for m in rows:
            r = m.pop("_pdf")
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertIn("no-store", r["Cache-Control"])
            self.assertEqual(r["X-Ekspor-SHA256"], hashlib.sha256(r.content).hexdigest())
            self.assertEqual(r["X-Ekspor-Status"], m["status"])
            # Same layout as the individual Export PDF: RS = official template + Daftar Lampiran; Pratama/PLKB = form.
            terpisah = m["id"] == str(self.draft.pk)
            self.assertEqual(r["X-Ekspor-Lampiran"],
                             "TERPISAH" if terpisah else "TERGABUNG" if m["formulir"] == "RS" else "TIDAK_ADA")
            self.assertEqual(r["X-Ekspor-Catatan"], "LAMPIRAN_TIDAK_DAPAT_DIGABUNG" if terpisah
                             # "A20": "tidak" and "jawaban_lama" are not answers of today's Pratama form
                             else "JAWABAN_DI_LUAR_TEMPLATE:2" if m["id"] == str(self.pr.pk) else "")
            pages = PdfReader(io.BytesIO(r.content)).pages
            texts[m["id"]], pdfs[m["id"]] = "\n".join(p.extract_text() for p in pages), r.content
            self.assertTrue(texts[m["id"]].startswith(judul[m["formulir"]]), texts[m["id"]][:80])
            for generik in ("SALINAN", "BELUM DIVERIFIKASI", "Belum diisi", "Isian Tersimpan", "Status saat diekspor"):
                self.assertNotIn(generik, texts[m["id"]])
            if m["formulir"] == "RS" and not terpisah:
                self.assertEqual(len(pages), 5)
                self.assertEqual([tuple(map(float, p.mediabox[2:])) for p in pages[:4]], [(595.0, 842.0)] * 4)
                self.assertIn(m["nama"], texts[m["id"]])
                self.assertIn("DAFTAR LAMPIRAN", texts[m["id"]])
        draft = texts[str(self.draft.pk)]
        # Official overlay: the address box keeps its two printed lines and shortens longer text with "...".
        self.assertIn("Baris <awal> & teks", draft)
        self.assertNotIn("UJUNG ALAMAT", draft)
        self.assertNotIn("DAFTAR LAMPIRAN", draft)  # its SIP file is missing from storage: form pages only, noted
        self.assertEqual(len(PdfReader(io.BytesIO(pdfs[str(self.draft.pk)])).pages), 4)
        self.assertIn("Alamat Pratama Uji", texts[str(self.pr.pk)])
        self.assertNotIn("Isi Pratama Uji", texts[str(self.pr.pk)])  # legacy key has no place on the official form
        self.assertIn("Alamat PLKB Uji", texts[str(self.pl.pk)])
        self.assertEqual(texts[str(self.pl.pk)].count("(•)"), 1)  # the one stored PLKB answer (B35) is marked
        self.assertEqual(before, [list(qs.values()) for qs in (
            Kredensial.objects.all(), IdentitasPLKK.objects.all(), AspekSarpras.objects.all(),
            KredensialPLKB.objects.all(), FormulirPratama.objects.all())])
        self.assertEqual(LogEksporMonitoring.objects.filter(aksi="PDF_FORMULIR", hasil="TERSEDIA").count(), 8)
        self.assertFalse(ExportPDF.objects.exists())  # no export version is created by the Kanwil download
        self.assertGreater(KuotaInventarisEkspor.objects.get(ekspor_id=job["id"]).byte, 0)

    def test_kanwil_wajib_kanwil_asli(self):
        start = reverse("monitoring:ekspor_semua_mulai")
        for nilai in (None, "", "abc", "-1", "0", "9999999", str(self.w_demo.pk), "1e3", f" {self.w_a.pk}"):
            LogEksporMonitoring.objects.filter(aksi="PERMOHONAN").update(waktu=timezone.now() - timedelta(minutes=1))
            r = self.client.post(start, {} if nilai is None else {"wilayah": nilai})
            self.assertEqual((r.status_code, r.json()["galat"]), (400, "KANWIL_TIDAK_VALID"), nilai)
        self.assertFalse(EksporMonitoring.objects.exists())
        self.assertEqual(LogEksporMonitoring.objects.filter(aksi="INVENTARIS", hasil="KANWIL_TIDAK_VALID").count(), 9)

    def test_kanwil_melebihi_batas_satu_zip_ditolak_jelas(self):
        with patch("apps.monitoring.ekspor_views.kuota_ekspor.BYTE_INVENTARIS", 100):
            r = self.mulai()
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["galat"], "BATAS_INVENTARIS")
        self.assertIn("satu ZIP", r.json()["pesan"])
        self.assertFalse(EksporMonitoring.objects.exists())

    def test_laporan_satu_zip_kanwil_dengan_sha256(self):
        job = self.mulai().json()
        lapor = reverse("monitoring:ekspor_lapor")
        sha = hashlib.sha256(b"zip-uji").hexdigest()
        dasar = {"job": job["id"], "bagian": 0, "hasil": "LENGKAP", "jawaban_gagal": 1, "file_gagal": 1}
        r = self.client.post(lapor, {**dasar, "unduhan": "DISERAHKAN", "sha256_zip": sha, "byte_zip": "1234"})
        self.assertEqual(r.status_code, 200)
        for salah in ({"sha256_zip": sha.upper(), "byte_zip": "1"}, {"sha256_zip": sha[:-1], "byte_zip": "1"},
                      {"sha256_zip": sha}, {"byte_zip": "12"}, {"sha256_zip": sha, "byte_zip": "-1"},
                      {"sha256_zip": sha, "byte_zip": "1" * 14}, {"jawaban_gagal": 2}):
            self.assertEqual(self.client.post(lapor, {**dasar, **salah}).status_code, 400, salah)
        # Counts of the whole inventory: 6 submissions and 1 file in Kanwil A.
        r = self.client.post(lapor, {**dasar, "hasil": "PARSIAL", "jawaban_gagal": 7, "file_gagal": 2})
        self.assertEqual(r.status_code, 200)
        r = self.client.post(lapor, {**dasar, "hasil": "PARSIAL", "jawaban_gagal": 8, "file_gagal": 1})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(lapor, {**dasar, "bagian": 1, "sha256_zip": sha, "byte_zip": "1"})
        self.assertEqual(r.status_code, 400)
        filtered = self.client.post(reverse("monitoring:ekspor_mulai"), {"lampiran": "on"}).json()
        self.assertEqual(self.client.post(lapor, {**dasar, "job": filtered["id"]}).status_code, 404)
        log = LogEksporMonitoring.objects.filter(aksi="HASIL_BROWSER").order_by("pk").first()
        self.assertEqual((log.rincian["bagian"], log.rincian["sha256_zip"], log.rincian["byte_zip"], log.rincian["unduhan"],
                          log.rincian["jumlah"], log.rincian["jumlah_file"]), (0, sha, 1234, "DISERAHKAN", 6, 1))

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
        kanwil = {"wilayah": self.w_a.pk}
        self.assertEqual(Client().post(start, kanwil).status_code, 503)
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
        self.assertEqual(guarded.post(start, kanwil).status_code, 403)
        token = guarded.cookies["csrftoken"].value
        self.assertEqual(guarded.post(start, kanwil, HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.user.user_permissions.remove(self.izin)
        self.assertEqual(guarded.post(start, kanwil, HTTP_X_CSRFTOKEN=token).status_code, 403)
        self.assertEqual(guarded.post("/api/autosave/", HTTP_X_CSRFTOKEN=token).status_code, 503)

    def _klik(self, klien=None):
        # Spread clicks beyond the 15-second burst limit; that limit is tested separately.
        LogEksporMonitoring.objects.filter(aksi="PERMOHONAN").update(waktu=timezone.now() - timedelta(minutes=1))
        return (klien or self.client).post(reverse("monitoring:ekspor_semua_mulai"), {"wilayah": self.w_a.pk})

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
        r = self.client.post(reverse("monitoring:ekspor_semua_mulai"), {"wilayah": self.w_a.pk})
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

    def test_halaman_11_kanwil_satu_tombol_zip_tanpa_bagian_dan_pemilih_folder(self):
        from django.conf import settings

        html = self.client.get(reverse("monitoring:ekspor_semua")).content.decode()
        self.assertEqual(html.count('data-aksi="unduh"'), 11)
        for judul in ("Kanwil", "Download"):
            self.assertIn(f'<th scope="col">{judul}</th>', html)
        for judul in ("Jumlah Formulir", "Jumlah Kantor Cabang"):
            self.assertIn(f'<th scope="col" class="angka">{judul}</th>', html)
        self.assertIn(f'data-wilayah="{self.w_a.pk}" data-nama="{self.w_a.nama}"', html)
        for lama in ("BAGIAN-0", "Lanjutkan Unduhan", "Download Semua Formulir (ZIP)", "data-multi", "ekspor-lanjut"):
            self.assertNotIn(lama, html)
        script = (settings.BASE_DIR / "static/js/monitoring-ekspor.js").read_text(encoding="utf-8")
        for lama in ("showDirectoryPicker", "getFileHandle", "BAGIAN-", "createWritable"):
            self.assertNotIn(lama, script)
        self.assertIn("link.download = filename", script)
        self.assertIn('-TIDAK-LENGKAP"}.zip', script)
