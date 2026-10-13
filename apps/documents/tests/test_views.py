"""Endpoint dokumen: upload, ganti, ekstraksi ulang, konfirmasi, unduh, dan otorisasinya."""

from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen, StatusProses, StatusVerifikasi, VerifikasiDokumen
from apps.documents.services import PESAN_OCR_GAGAL
from apps.kredensial.models import Kredensial, StatusKredensial

from .fixtures import (
    TEKS_DURASI_DENGAN_DASAR,
    TEKS_DURASI_TANPA_DASAR,
    DokumenTestMixin,
    EkstraktorPalsu,
    gambar,
    pdf_teks,
    teks_sip,
    unggah,
    unggah_pdf,
)


def pesan(response):
    return [m.message for m in response.context["messages"]]


def pesan_terakhir(response):
    return pesan(response)[-1]


class DokumenViewTestBase(DokumenTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.kredensial = self.buat_kredensial()
        self.url_legalitas = reverse("kredensial:legalitas", args=[self.kredensial.pk])

    def url(self, nama, *args, kredensial=None):
        return reverse(f"documents:{nama}", args=[(kredensial or self.kredensial).pk, *args])

    def upload(self, slug="izin-operasional", berkas=None, kredensial=None, data=None, **kwargs):
        prefix = "izin" if slug == "izin-operasional" else "sip"
        payload = {f"{prefix}-berkas": berkas or unggah_pdf(), **(data or {})}
        return self.client.post(self.url("upload", slug, kredensial=kredensial), payload, **kwargs)

    def dokumen_terakhir(self, jenis=JenisDokumen.IZIN_OPERASIONAL):
        return Dokumen.objects.filter(jenis=jenis).latest("pk")

    def konfirmasi(self, dokumen, data, kredensial=None, **kwargs):
        payload = {f"dok{dokumen.pk}-{k}": v for k, v in data.items()}
        return self.client.post(self.url("konfirmasi", dokumen.pk, kredensial=kredensial), payload, **kwargs)


class UploadViewTests(DokumenViewTestBase):
    def test_upload_pdf_valid_lalu_ekstraksi_dan_tampil_untuk_review(self):
        response = self.upload(follow=True)

        dokumen = self.dokumen_terakhir()
        self.assertEqual(response.redirect_chain, [(f"{self.url_legalitas}#dokumen-{dokumen.pk}", 302)])
        self.assertIn("berhasil diekstraksi", pesan(response)[0])
        self.assertEqual(dokumen.kredensial, self.kredensial)
        self.assertEqual(dokumen.status_proses, StatusProses.EXTRACTED)
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)
        # Field hasil ekstraksi tampil editable + tombol konfirmasi; status & metode tampil.
        self.assertContains(response, f'name="dok{dokumen.pk}-tanggal_berakhir" value="2030-12-31"')
        self.assertContains(response, f'name="dok{dokumen.pk}-nomor" value="503/0001/IO/UJI/2025"')
        self.assertContains(response, "Konfirmasi hasil dokumen")
        self.assertContains(response, "Hasil ekstraksi sementara")
        self.assertContains(response, "Teks digital PDF (tanpa OCR)")
        self.assertContains(response, "Perlu review admin")
        self.assertContains(response, "izin.pdf")

    def test_upload_jpg_dan_png_valid(self):
        for slug, nama, isi in (("sip", "sip.jpg", gambar("JPEG")), ("sip", "sip.png", gambar("PNG"))):
            with self.subTest(nama=nama):
                self.ekstraktor.teks = teks_sip()
                response = self.upload(slug, unggah(nama, isi))
                dokumen = self.dokumen_terakhir(JenisDokumen.SIP)
                self.assertRedirects(response, f"{self.url_legalitas}#dokumen-{dokumen.pk}", fetch_redirect_response=False)
                self.assertEqual(dokumen.nama_file_asli, nama)
                self.assertEqual(dokumen.kredensial, self.kredensial)

    def test_file_kosong_dan_format_invalid_ditolak_tanpa_menyimpan(self):
        for berkas, pesan_error in (
            (unggah("kosong.pdf", b""), "File kosong"),
            (unggah("skrip.exe", b"MZ..."), "Format file tidak didukung"),
            (unggah("catatan.txt", b"halo"), "Format file tidak didukung"),
            (unggah("palsu.pdf", b"<html>bukan pdf</html>"), "Isi file tidak sesuai"),
            (unggah("palsu.png", gambar("JPEG")), "Isi file tidak sesuai"),
        ):
            with self.subTest(nama=berkas.name):
                response = self.upload(berkas=berkas)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, pesan_error)
                self.assertIn("File belum diupload", pesan(response)[0])
        self.assertEqual(Dokumen.objects.count(), 0)
        self.assertEqual(list(Path(self.media_root).rglob("*.*")), [])

    def test_tanpa_file_ditolak(self):
        response = self.client.post(self.url("upload", "izin-operasional"), {})
        self.assertContains(response, "Pilih file yang akan diupload.")
        self.assertEqual(Dokumen.objects.count(), 0)

    def test_nama_file_berbahaya_tidak_menjadi_path_storage(self):
        for nama in ("../../../config/settings.py.pdf", "..\\..\\evil.pdf", "/etc/passwd.pdf", "<img src=x onerror=1>.pdf"):
            with self.subTest(nama=nama):
                self.upload(berkas=unggah(nama, pdf_teks("uji")))
                dokumen = self.dokumen_terakhir()
                self.assertRegex(dokumen.file.name, r"^legalitas/izin_operasional/[0-9a-f]{32}\.pdf$")
                self.assertNotIn("/", dokumen.nama_file_asli)
                self.assertNotIn("\\", dokumen.nama_file_asli)
                path = (Path(self.media_root) / dokumen.file.name).resolve()
                self.assertTrue(path.is_file())
                self.assertTrue(str(path).startswith(str(Path(self.media_root).resolve())))
        halaman = self.client.get(self.url_legalitas)
        self.assertNotContains(halaman, "<img src=x")
        self.assertContains(halaman, "&lt;img src=x onerror=1&gt;.pdf")

    def test_jenis_tidak_dikenal_404_dan_get_tidak_diizinkan(self):
        self.assertEqual(self.upload("daftar-dokter").status_code, 404)
        self.assertEqual(self.client.get(self.url("upload", "sip")).status_code, 405)

    def test_ocr_gagal_file_tetap_ada_dan_isi_manual(self):
        self.ekstraksi_gagal("Tesseract OCR belum terpasang (uji).")

        response = self.upload(berkas=unggah("scan.png", gambar("PNG")), follow=True)

        dokumen = self.dokumen_terakhir()
        self.assertEqual(pesan(response), [f"File berhasil diupload. {PESAN_OCR_GAGAL}"])
        self.assertContains(response, "OCR gagal. Silakan isi data dokumen secara manual.")
        self.assertContains(response, "Tesseract OCR belum terpasang (uji).")
        self.assertEqual(dokumen.status_proses, StatusProses.FAILED)
        self.assertTrue((Path(self.media_root) / dokumen.file.name).is_file())
        # Form manual tersedia (kosong) dan dapat dikonfirmasi.
        self.assertContains(response, f'name="dok{dokumen.pk}-tanggal_berakhir"')
        self.konfirmasi(dokumen, {"nomor": "1/IO/2025", "tanggal_berakhir": "2030-01-31"})
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.VERIFIED)

    def test_ekstraksi_ulang_dan_paksa_ocr_dari_halaman(self):
        self.ekstraksi_gagal()
        self.upload()
        dokumen = self.dokumen_terakhir()
        self.ekstraktor = EkstraktorPalsu(teks="NOMOR : 7/IO/2025\nberlaku sampai dengan 1 Januari 2031")

        response = self.client.post(self.url("proses", dokumen.pk), {"paksa_ocr": "1"}, follow=True)

        self.assertTrue(self.ekstraktor.paksa_ocr)
        self.assertIn("Ekstraksi ulang selesai", pesan(response)[-1])
        self.assertContains(response, f'name="dok{dokumen.pk}-tanggal_berakhir" value="2031-01-01"')
        self.assertContains(response, "Paksa OCR (abaikan teks digital PDF)")
        self.assertEqual(dokumen.hasil_ekstraksi.count(), 2)

    def test_upload_ulang_menyimpan_histori(self):
        self.upload(berkas=unggah_pdf("izin-2024.pdf"))
        lama = self.dokumen_terakhir()

        response = self.upload(berkas=unggah_pdf("izin-2025.pdf"), follow=True)

        baru = self.dokumen_terakhir()
        lama.refresh_from_db()
        self.assertFalse(lama.is_current)
        self.assertTrue(baru.is_current)
        self.assertTrue((Path(self.media_root) / lama.file.name).is_file())
        self.assertContains(response, "Histori dokumen sebelumnya (1)")
        self.assertContains(response, "izin-2024.pdf")
        unduhan = self.client.get(self.url("unduh", lama.pk))
        self.addCleanup(unduhan.close)  # tutup handle file (di Windows file terbuka tidak bisa dihapus)
        self.assertEqual(unduhan.status_code, 200)  # histori tetap bisa dibuka

    def test_ganti_sip_tertentu(self):
        self.ekstraktor.teks = teks_sip()
        self.upload("sip", unggah_pdf("sip-a.pdf"))
        self.upload("sip", unggah_pdf("sip-b.pdf"))
        sip_a, sip_b = Dokumen.objects.filter(jenis=JenisDokumen.SIP).order_by("pk")

        self.client.post(self.url("ganti", sip_a.pk), {f"ganti{sip_a.pk}-berkas": unggah_pdf("sip-a-baru.pdf")})

        sip_a.refresh_from_db()
        sip_b.refresh_from_db()
        self.assertFalse(sip_a.is_current)
        self.assertTrue(sip_b.is_current)
        self.assertEqual(Dokumen.objects.get(menggantikan=sip_a).nama_file_asli, "sip-a-baru.pdf")


class KonfirmasiViewTests(DokumenViewTestBase):
    def setUp(self):
        super().setUp()
        self.upload()
        self.dokumen = self.dokumen_terakhir()

    def test_koreksi_admin_menjadi_verified_tanpa_mengubah_raw(self):
        hasil = HasilEkstraksi.objects.get(dokumen=self.dokumen)

        response = self.konfirmasi(
            self.dokumen, {"nomor": "503/0001/IO/UJI/2025", "tanggal_berakhir": "2029-06-30"}, follow=True
        )

        self.assertIn("berhasil dikonfirmasi", pesan_terakhir(response))
        verifikasi = VerifikasiDokumen.objects.get(dokumen=self.dokumen)
        self.assertEqual(verifikasi.tanggal_berakhir, date(2029, 6, 30))
        self.assertIn("tanggal_berakhir", verifikasi.field_dikoreksi)
        self.assertEqual(HasilEkstraksi.objects.get(pk=hasil.pk).field_terparsing["tanggal_berakhir"], "2030-12-31")
        self.assertContains(response, "Dikoreksi admin dari hasil OCR")
        self.assertContains(response, "Perbarui konfirmasi")
        self.assertContains(response, "berlaku sampai 30-06-2029")

    def test_tanggal_berakhir_kosong_tidak_dapat_dikonfirmasi(self):
        response = self.konfirmasi(self.dokumen, {"nomor": "1/IO", "tanggal_berakhir": ""})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Wajib diisi sebelum konfirmasi.")
        self.dokumen.refresh_from_db()
        self.assertEqual(self.dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)

    def test_tanggal_tidak_wajar_ditolak(self):
        response = self.konfirmasi(
            self.dokumen, {"nomor": "1/IO", "tanggal_mulai_berlaku": "2031-01-01", "tanggal_berakhir": "2030-01-01"}
        )
        self.assertContains(response, "tidak boleh setelah tanggal berakhir")
        response = self.konfirmasi(self.dokumen, {"nomor": "1/IO", "tanggal_berakhir": "1900-01-01"})
        self.assertContains(response, "Tahun harus antara")
        self.assertFalse(VerifikasiDokumen.objects.exists())

    def test_konfirmasi_izin_kedaluwarsa_memberi_peringatan(self):
        response = self.konfirmasi(self.dokumen, {"nomor": "1/IO", "tanggal_berakhir": "2026-10-06"}, follow=True)
        self.assertIn("KEDALUWARSA", pesan_terakhir(response))
        self.assertContains(response, "Kedaluwarsa")

    def test_sip_tanpa_tanggal_berakhir_ditolak_termasuk_post_manipulasi(self):
        self.ekstraktor.teks = "Nomor : 1/SIP/2024\nNama : dr. Uji"
        self.upload("sip")
        sip = self.dokumen_terakhir(JenisDokumen.SIP)

        halaman = self.client.get(self.url_legalitas)
        self.assertNotContains(halaman, "tidak mencantumkan tanggal berakhir")
        self.assertNotContains(halaman, f'name="dok{sip.pk}-tanpa_tanggal_berakhir"')

        for data in (
            {"nama_dokter": "dr. Uji", "nomor": "1/SIP/2024"},
            {"nama_dokter": "dr. Uji", "nomor": "1/SIP/2024", "tanpa_tanggal_berakhir": "on"},  # field lama dikirim manual
        ):
            with self.subTest(data=data):
                response = self.konfirmasi(sip, data)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Wajib diisi sebelum konfirmasi.")
        sip.refresh_from_db()
        self.assertEqual(sip.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)
        self.assertFalse(VerifikasiDokumen.objects.filter(dokumen=sip).exists())


class InfoDurasiViewTests(DokumenViewTestBase):
    def test_tanggal_dasar_dan_durasi_tampil_terpisah_dan_belum_terverifikasi(self):
        self.ekstraktor.teks = TEKS_DURASI_DENGAN_DASAR
        response = self.upload(follow=True)
        dokumen = self.dokumen_terakhir()

        self.assertContains(response, "Tanggal dasar terdeteksi")
        self.assertContains(response, "10 Januari 2025")
        self.assertContains(response, "Durasi terdeteksi")
        self.assertContains(response, "5 tahun")
        self.assertContains(response, "BELUM TERVERIFIKASI")
        self.assertContains(response, "sistem tidak menghitungnya")
        # Tidak ada tanggal hasil perhitungan, tidak ada tombol/saran, dan kolom tanggal berakhir kosong.
        for terlarang in ("Saran tanggal berakhir", "js-pakai-saran", "2030-01-09", "2030-01-10", "09-01-2030", "10-01-2030"):
            self.assertNotContains(response, terlarang)
        self.assertContains(response, f'<input type="date" name="dok{dokumen.pk}-tanggal_berakhir" id=')
        self.assertNotContains(response, f'name="dok{dokumen.pk}-tanggal_berakhir" value=')
        self.assertContains(response, "Perlu review admin")
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)

    def test_admin_mengonfirmasi_tanggal_berakhir_final_secara_eksplisit(self):
        self.ekstraktor.teks = TEKS_DURASI_DENGAN_DASAR
        self.upload()
        dokumen = self.dokumen_terakhir()

        response = self.konfirmasi(dokumen, {"nomor": "503/0002/IO/UJI/2023", "tanggal_berakhir": ""})
        self.assertContains(response, "Wajib diisi sebelum konfirmasi.")
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)

        response = self.konfirmasi(
            dokumen, {"nomor": "503/0002/IO/UJI/2023", "tanggal_berakhir": "2030-01-09"}, follow=True
        )

        self.assertNotContains(response, "BELUM TERVERIFIKASI")  # info durasi hilang setelah terverifikasi
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.VERIFIED)
        self.assertEqual(dokumen.verifikasi_terakhir.tanggal_berakhir, date(2030, 1, 9))

    def test_durasi_tanpa_tanggal_dasar_tanpa_informasi_dan_perlu_isi_manual(self):
        self.ekstraktor.teks = TEKS_DURASI_TANPA_DASAR
        response = self.upload(follow=True)

        self.assertContains(response, "tanggal dasarnya tidak jelas")
        self.assertNotContains(response, "Tanggal dasar terdeteksi")
        self.assertContains(response, "Perlu review admin")


class ManipulasiLintasKredensialTests(DokumenViewTestBase):
    def setUp(self):
        super().setUp()
        self.lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        self.upload(kredensial=self.lain)
        self.dok_lain = self.dokumen_terakhir()

    def test_field_kredensial_di_body_post_diabaikan(self):
        self.upload(data={"kredensial": self.lain.pk, "kredensial_id": self.lain.pk, "izin-kredensial": self.lain.pk})

        dokumen = self.dokumen_terakhir()
        self.assertEqual(dokumen.kredensial, self.kredensial)
        self.dok_lain.refresh_from_db()
        self.assertTrue(self.dok_lain.is_current)  # izin kredensial lain tidak tergantikan

    def test_dokumen_kredensial_lain_tidak_dapat_diakses_lewat_url_kredensial_ini(self):
        for nama, metode, data in (
            ("unduh", "get", {}),
            ("konfirmasi", "post", {f"dok{self.dok_lain.pk}-nomor": "X", f"dok{self.dok_lain.pk}-tanggal_berakhir": "2030-01-01"}),
            ("proses", "post", {}),
            ("ganti", "post", {f"ganti{self.dok_lain.pk}-berkas": unggah_pdf()}),
        ):
            with self.subTest(aksi=nama):
                response = getattr(self.client, metode)(self.url(nama, self.dok_lain.pk), data)
                self.assertEqual(response.status_code, 404)
        self.dok_lain.refresh_from_db()
        self.assertEqual(self.dok_lain.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)
        self.assertTrue(self.dok_lain.is_current)
        self.assertEqual(self.kredensial.dokumen.count(), 0)


class AksesDokumenTests(DokumenViewTestBase):
    def setUp(self):
        super().setUp()
        self.upload()
        self.dokumen = self.dokumen_terakhir()
        self.url_unduh = self.url("unduh", self.dokumen.pk)

    def test_admin_dapat_mengunduh_dengan_header_aman(self):
        response = self.client.get(self.url_unduh)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response["Content-Disposition"].startswith("inline"))
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))

    def test_anonim_dan_non_admin_ditolak(self):
        aksi = [
            ("get", self.url_unduh, {}),
            ("post", self.url("upload", "izin-operasional"), {"izin-berkas": unggah_pdf()}),
            ("post", self.url("konfirmasi", self.dokumen.pk), {f"dok{self.dokumen.pk}-nomor": "X"}),
            ("post", self.url("proses", self.dokumen.pk), {}),
        ]
        self.client.logout()
        for metode, url, data in aksi:
            with self.subTest(user="anonim", url=url):
                response = getattr(self.client, metode)(url, data)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("accounts:login")))

        bukan_admin = get_user_model().objects.create_user("biasa", password="x", is_staff=False)
        for metode, url, data in aksi:
            with self.subTest(user="non-admin", url=url):
                self.client.force_login(bukan_admin)
                response = getattr(self.client, metode)(url, data)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("accounts:login")))
        self.assertEqual(Dokumen.objects.count(), 1)
        self.assertFalse(VerifikasiDokumen.objects.exists())

    def test_tidak_ada_url_media_publik(self):
        # storage/ tidak pernah disajikan sebagai static/media: tidak ada route sama sekali.
        for login in (False, True):
            if login:
                self.client.force_login(self.admin)
            else:
                self.client.logout()
            for prefix in ("/media/", "/storage/", "/static/../storage/"):
                with self.subTest(login=login, prefix=prefix):
                    self.assertEqual(self.client.get(f"{prefix}{self.dokumen.file.name}").status_code, 404)

    def test_file_hilang_di_storage_404(self):
        (Path(self.media_root) / self.dokumen.file.name).unlink()
        self.assertEqual(self.client.get(self.url_unduh).status_code, 404)

    def test_kredensial_terkunci_menolak_perubahan_dokumen_tetapi_boleh_membaca(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        url_detail = reverse("kredensial:detail", args=[self.kredensial.pk])

        for url, data in (
            (self.url("upload", "izin-operasional"), {"izin-berkas": unggah_pdf()}),
            (self.url("konfirmasi", self.dokumen.pk), {f"dok{self.dokumen.pk}-nomor": "X", f"dok{self.dokumen.pk}-tanggal_berakhir": "2030-01-01"}),
            (self.url("proses", self.dokumen.pk), {}),
        ):
            with self.subTest(url=url):
                self.assertRedirects(self.client.post(url, data), url_detail)
        self.assertEqual(Dokumen.objects.count(), 1)
        self.assertFalse(VerifikasiDokumen.objects.exists())
        unduhan = self.client.get(self.url_unduh)
        self.addCleanup(unduhan.close)  # tutup handle file (di Windows file terbuka tidak bisa dihapus)
        self.assertEqual(unduhan.status_code, 200)
