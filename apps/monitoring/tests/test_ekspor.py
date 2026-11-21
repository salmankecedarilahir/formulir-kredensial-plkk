import hashlib
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.documents.models import Dokumen
from apps.documents.streaming import GalatStream, _tujuan_blob, cek_stream
from apps.kredensial.models import IdentitasPLKK, StatusKredensial
from apps.monitoring.ekspor_data import MAX_FILE, MIB
from apps.monitoring.models import DraftDihapus, LogEksporMonitoring
from apps.pratama.models import FormulirPratama

from .base import DataMonitoring, akun, masuk


@override_settings(MONITORING_EKSPOR_AKTIF=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class EksporTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.user = akun()
        cls.izin = Permission.objects.get(content_type__app_label="monitoring", codename="ekspor_nasional")
        cls.user.user_permissions.add(cls.izin)
        cls.satu = cls.rs(cls.rs_1)
        IdentitasPLKK.objects.create(kredensial=cls.satu, alamat="<script>uji</script>")
        for i, status in enumerate(StatusKredensial.values[1:], start=2):
            cls.rs(cls.rs_1, versi=i, status=status)
        cls.pr = cls.pratama(cls.klinik)
        FormulirPratama.objects.create(kredensial=cls.pr, jawaban={"uji": False})
        cls.fb = cls.faskes_baru(cls.baru)
        cls.pl = cls.plkb(cls.w_a, cls.k_a2, "PLKB Sintetis", revisi=1)
        cls.dihapus = cls.rs(cls.rs_2)
        DraftDihapus.objects.create(kredensial=cls.dihapus)
        cls.rs(cls.demo)
        cls.byte = b"lampiran sintetis"
        cls.path = "legalitas/sip/" + "a" * 32 + ".pdf"
        cls.doc = Dokumen.objects.create(kredensial=cls.satu, jenis="SIP", file=cls.path,
                                         nama_file_asli="../../CON\\uji.pdf", tipe_file="PDF",
                                         ukuran_byte=len(cls.byte), sha256=hashlib.sha256(cls.byte).hexdigest())

    def setUp(self):
        self.storage = tempfile.TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        setting = self.settings(MEDIA_ROOT=self.storage.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.file = Path(self.storage.name, self.path)
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(self.byte)
        masuk(self.client)

    def mulai(self, **data):
        return self.client.post(reverse("monitoring:ekspor_mulai"), {"lampiran": "on", **data})

    def test_satu_draft_formulir_dan_stream(self):
        job = self.mulai(sumber="KREDENSIAL", objek_id=self.satu.pk).json()
        part = self.client.get(job["bagian"][0]["url"]).json()
        self.assertEqual(job["jumlah"], 1)
        self.assertEqual(part["anggota"][0]["status"], "DRAFT")
        jawaban = self.client.get(part["anggota"][0]["url"]).json()
        self.assertEqual(jawaban["identitas_plkk"]["alamat"], "<script>uji</script>")
        self.assertEqual(jawaban["identitas_plkk"]["email"], "")
        self.assertNotIn("pemilik_browser", str(jawaban))
        response = self.client.get(part["lampiran"][0]["url"])
        self.assertTrue(response.streaming)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(b"".join(response.streaming_content), self.byte)
        response.close()
        self.satu.refresh_from_db()
        self.assertEqual(self.satu.status, "DRAFT")

    def test_rekonsiliasi_dan_filter(self):
        nasional = self.mulai().json()
        rows = [r for b in nasional["bagian"] for r in self.client.get(b["url"]).json()["anggota"]]
        self.assertEqual(nasional["jumlah"], 8)
        self.assertEqual(len({(r["sumber"], r["id"]) for r in rows}), 8)
        self.assertEqual({r["status"] for r in rows}, set(StatusKredensial.values))
        self.assertEqual({r["kategori"] for r in rows}, {"RS", "PRATAMA", "FASKES_BARU", "PLKB"})
        self.assertEqual(self.mulai(wilayah=self.w_a.pk, kantor=self.k_a1.pk, periode=2027, jenis="RS").json()["jumlah"], 5)
        self.assertEqual(self.mulai(wilayah=self.w_b.pk).json()["jumlah"], 2)
        self.assertEqual(self.mulai(wilayah=self.w_a.pk, kantor=self.k_b1.pk).status_code, 400)
        self.assertEqual(self.mulai(dihapus="on").status_code, 403)
        self.assertEqual(self.mulai(sumber="KREDENSIAL", objek_id=self.dihapus.pk).json()["jumlah"], 0)

    def test_tanpa_ulang_tanpa_lampiran_dan_cabang_belum_terpetakan(self):
        self.rs_2.kantor = None
        self.rs_2.save(update_fields=["kantor"])
        belum = self.rs(self.rs_2, versi=2)
        job = self.mulai(sumber="KREDENSIAL", objek_id=belum.pk, wilayah=self.w_a.pk).json()
        part = self.client.get(job["bagian"][0]["url"]).json()
        self.assertIsNone(part["anggota"][0]["kantor_id"])
        self.assertEqual(self.client.get(part["anggota"][0]["url"]).status_code, 200)
        job = self.mulai(tanpa_ulang="on", lampiran="").json()
        self.assertEqual((job["jumlah"], job["jumlah_file"]), (4, 0))
        self.assertEqual(self.mulai(status="DRAFT", tanpa_draft="on").status_code, 400)

    def test_csrf_izin_eksplisit_dan_isolasi_job(self):
        url = reverse("monitoring:ekspor_mulai")
        self.assertEqual(Client().post(url).status_code, 302)
        csrf = Client(enforce_csrf_checks=True)
        csrf.get(reverse("monitoring:masuk"))
        token = csrf.cookies["csrftoken"].value
        self.assertEqual(masuk(csrf, HTTP_X_CSRFTOKEN=token).status_code, 302)
        self.assertEqual(csrf.post(url).status_code, 403)
        self.assertEqual(csrf.post(url, HTTP_X_CSRFTOKEN=csrf.cookies["csrftoken"].value).status_code, 200)
        job = self.mulai().json()
        endpoint = job["bagian"][0]["url"]
        self.assertEqual(csrf.get(endpoint).status_code, 404)  # same account, different monitoring session
        lain = akun("lain-uji", is_superuser=True)
        self.client.logout()
        masuk(self.client, username=lain.username)
        self.assertEqual(self.client.post(url).status_code, 403)
        lain.user_permissions.add(self.izin)
        self.assertEqual(self.client.get(endpoint).status_code, 404)
        self.client.logout()
        masuk(self.client)
        self.user.user_permissions.remove(self.izin)
        self.assertEqual(self.client.get(endpoint).status_code, 403)

    def test_dokumen_hilang_dan_draft_dihapus_sesudah_inventaris(self):
        job = self.mulai(sumber="KREDENSIAL", objek_id=self.satu.pk).json()
        part = self.client.get(job["bagian"][0]["url"]).json()
        url = part["lampiran"][0]["url"]
        self.file.unlink()
        self.assertEqual(self.client.get(url).status_code, 404)
        DraftDihapus.objects.create(kredensial=self.satu)
        self.assertEqual(self.client.get(part["anggota"][0]["url"]).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 404)
        redacted = self.client.get(job["bagian"][0]["url"]).json()
        self.assertEqual(redacted["anggota"][0]["galat"], "CAKUPAN_BERUBAH")
        self.assertNotIn(self.satu.nama_faskes_snapshot, str(redacted))
        self.assertEqual(redacted["lampiran"][0]["galat"], "CAKUPAN_BERUBAH")

    def test_draft_dihapus_memerlukan_dua_izin_saat_meminta_dan_membaca(self):
        izin_hapus = Permission.objects.get(codename="kelola_draft", content_type__app_label="monitoring")
        self.user.user_permissions.add(izin_hapus)
        job = self.mulai(dihapus="on", sumber="KREDENSIAL", objek_id=self.dihapus.pk).json()
        endpoint = job["bagian"][0]["url"]
        self.assertIsNotNone(self.client.get(endpoint).json()["anggota"][0]["dihapus_pada"])
        self.user.user_permissions.remove(izin_hapus)
        self.assertEqual(self.client.get(endpoint).status_code, 404)

    def test_perubahan_jawaban_ref_file_dan_cabang(self):
        job = self.mulai(sumber="KREDENSIAL", objek_id=self.satu.pk).json()
        part = self.client.get(job["bagian"][0]["url"]).json()
        endpoint = part["anggota"][0]["url"]
        self.assertFalse(self.client.get(endpoint).json()["berubah_sejak_inventaris"])
        identitas = IdentitasPLKK.objects.get(kredensial=self.satu)
        identitas.alamat = "Versi sintetis setelah inventaris"
        identitas.save()
        hasil = self.client.get(endpoint).json()
        self.assertTrue(hasil["berubah_sejak_inventaris"])
        self.assertEqual(hasil["identitas_plkk"]["alamat"], identitas.alamat)
        Dokumen.objects.filter(pk=self.doc.pk).update(file="legalitas/sip/" + "b" * 32 + ".pdf")
        self.assertEqual(self.client.get(part["lampiran"][0]["url"]).status_code, 409)
        self.rs_1.kantor = self.k_a2
        self.rs_1.save(update_fields=["kantor"])
        self.assertEqual(self.client.get(endpoint).status_code, 404)

    def test_batas_file_pecah_bagian_dan_audit(self):
        for ukuran in (20 * MIB, 20 * MIB, MAX_FILE + 1):
            Dokumen.objects.create(kredensial=self.satu, jenis="SIP", file=self.path, nama_file_asli="uji.pdf",
                                   tipe_file="PDF", ukuran_byte=ukuran, sha256="a" * 64)
        job = self.mulai(sumber="KREDENSIAL", objek_id=self.satu.pk).json()
        self.assertEqual((job["jumlah"], job["jumlah_file"], len(job["bagian"])), (1, 4, 2))
        first, second = [self.client.get(b["url"]).json() for b in job["bagian"]]
        self.assertEqual([m["id"] for m in first["anggota"]], [str(self.satu.pk)])
        self.assertEqual(second["anggota"], [])
        self.assertTrue(all(f["bagian_jawaban"] == 1 for f in second["lampiran"]))
        self.assertEqual(second["lampiran"][-1]["galat"], "BATAS_FILE")
        r = self.client.post(reverse("monitoring:ekspor_lapor"), {"job": job["id"], "bagian": 2, "hasil": "PARSIAL",
                             "jawaban_gagal": 1, "file_gagal": 2})
        self.assertEqual(r.status_code, 200)
        audit = LogEksporMonitoring.objects.get(aksi="HASIL_BROWSER")
        self.assertEqual((audit.akun_id, audit.hasil, audit.rincian["file_gagal"]), (self.user.pk, "PARSIAL", 1))
        self.assertNotIn(self.path, str(list(LogEksporMonitoring.objects.values("rincian"))))

    def test_stream_ditolak_ulang_selagi_berjalan_dan_dipotong_saat_izin_dicabut(self):
        job = self.mulai(sumber="KREDENSIAL", objek_id=self.satu.pk).json()
        part = self.client.get(job["bagian"][0]["url"]).json()
        url = part["lampiran"][0]["url"]
        first = self.client.get(url)
        self.assertEqual(self.client.get(url).status_code, 429)
        first.close()  # release lease even if the response wasn't iterated

        @contextmanager
        def source(*_):
            def chunks():
                yield self.byte[:8]
                yield self.byte[8:]
                self.user.user_permissions.remove(self.izin)
            yield chunks()

        with patch("apps.monitoring.ekspor_views.buka_stream", source):
            response = self.client.get(url)
            self.assertTrue(response.streaming)
            self.assertEqual(b"".join(response.streaming_content), self.byte[:8])
            response.close()
        self.assertTrue(LogEksporMonitoring.objects.filter(aksi="BERKAS", hasil="STREAM_GAGAL").exists())
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_transport_menolak_key_berbahaya_deadline_dan_hash_salah(self):
        for path in ("https://example.test/a", "/legalitas/tes", "legalitas/../a.pdf", "legalitas/a?token=b", "legalitas\\test.pdf"):
            with self.subTest(path=path), self.assertRaises(GalatStream):
                _tujuan_blob(path, "vercel_blob_rw_TestID_token-test")
        with self.assertRaisesRegex(GalatStream, "Batas waktu"):
            list(cek_stream([b"a"], 1, "", lambda: True, 0))
        with self.assertRaisesRegex(GalatStream, "Integritas"):
            list(cek_stream([b"a"], 1, "0" * 64, lambda: True, float("inf")))

    def test_kuota_akun_melintasi_inventaris_dan_byte_tidak_dikembalikan_saat_batal(self):
        def url_baru():
            job = self.mulai(sumber="KREDENSIAL", objek_id=self.satu.pk).json()
            return self.client.get(job["bagian"][0]["url"]).json()["lampiran"][0]["url"]

        with patch("apps.monitoring.kuota_ekspor.BYTE_AKUN", len(self.byte)):
            first = self.client.get(url_baru())
            self.assertTrue(first.streaming)
            first.close()
            second = self.client.get(url_baru())
            self.assertEqual(second.status_code, 429)
            self.assertEqual(second.json()["galat"], "KUOTA_BYTE_AKUN")
            self.assertGreater(int(second["Retry-After"]), 0)

    def test_kuota_inventaris_menghitung_retry_dan_file_hilang(self):
        job = self.mulai(sumber="KREDENSIAL", objek_id=self.satu.pk).json()
        url = self.client.get(job["bagian"][0]["url"]).json()["lampiran"][0]["url"]
        self.file.unlink()
        with patch("apps.monitoring.kuota_ekspor.REQUEST_INVENTARIS", 2):
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.get(url).status_code, 404)
            blocked = self.client.get(url)
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked.json()["galat"], "KUOTA_REQUEST_INVENTARIS")
