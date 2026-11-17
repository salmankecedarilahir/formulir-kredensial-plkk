"""Hapus permanen kredensial yang belum final dari dashboard.

Syarat: status Draft / Sedang diisi DAN belum pernah dibuat PDF resmi. Penghapusan membersihkan isian, dokumen, file di
storage, dan jejak simpan draft (yang append-only) dalam satu transaksi; kredensial lain tidak tersentuh.
Fitur hanya efektif bila HAPUS_KREDENSIAL_AKTIF DAN AUTH_WAJIB aktif, dan hanya untuk pengguna login yang diberi izin
`kredensial.delete_kredensial`. Semua data fiktif.
"""

import os
from datetime import date
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group, Permission
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, OperationalError
from django.db.models import ProtectedError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from config.settings import env_bool
from apps.aspek_lainnya import services as aspek_lainnya_services
from apps.aspek_lainnya.models import AspekLainnya, LogAspekLainnya
from apps.aspek_lainnya.tests.base import jawaban_min as lainnya_min
from apps.documents import services as dokumen_services
from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen, VerifikasiDokumen
from apps.documents.tests.fixtures import unggah_pdf
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.export_pdf.tests.base import TEMPLATE_ADA, ExportTestBase
from apps.kredensial import services
from apps.kredensial.views import HapusKredensialView
from apps.kredensial.models import (
    AspekLegalitas,
    IdentitasPemilik,
    IdentitasPLKK,
    Kredensial,
    StatusKredensial,
)
from apps.sarpras import services as sarpras_services
from apps.sarpras.models import AspekSarpras, LogSarpras
from apps.sarpras.tests.base import jawaban_min as sarpras_min
from apps.sdm.models import (
    AspekSDM,
    DokterRekapSIP,
    DokterTerverifikasi,
    KandidatDokter,
    LogDaftarDokter,
    VerifikasiDaftarDokter,
)
from apps.sdm.tests.base import SDMTestMixin, daftar_dokter_umum
from apps.pratama.models import FormulirPratama

MODEL_PENDUKUNG = (
    FormulirPratama,  # Deletion policy explicitly rejects Pratama before touching any related data.
    DokterRekapSIP,
    IdentitasPLKK,
    IdentitasPemilik,
    AspekLegalitas,
    AspekSDM,
    AspekSarpras,
    AspekLainnya,
    Dokumen,
    HasilEkstraksi,
    VerifikasiDokumen,
    KandidatDokter,
    VerifikasiDaftarDokter,
    DokterTerverifikasi,
    LogDaftarDokter,
    LogSarpras,
    LogAspekLainnya,
)


def pesan(response):
    return [str(m) for m in response.context["messages"]]


# Kondisi fitur hapus AKTIF: saklar + login wajib. Pengguna tetap butuh izin eksplisit (lihat `penghapus`).
HAPUS_AKTIF = override_settings(HAPUS_KREDENSIAL_AKTIF=True, AUTH_WAJIB=True)


def izin_hapus():
    return Permission.objects.get(content_type__app_label="kredensial", codename="delete_kredensial")


def penghapus(username="penghapus", **kwargs):
    """Pengguna login (bukan staff/superuser) yang diberi izin hapus kredensial secara eksplisit."""
    user = get_user_model().objects.create_user(username, password="x", **kwargs)
    user.user_permissions.add(izin_hapus())
    return user


def galat_db(kode):
    """DatabaseError Django seperti hasil membungkus galat psycopg (SQLSTATE ada di `__cause__`)."""
    asal = Exception("galat driver uji")
    asal.sqlstate = kode
    galat = OperationalError("galat database uji")
    galat.__cause__ = asal
    return galat


class RelasiTerdaftarTests(TestCase):
    def test_semua_model_yang_merujuk_kredensial_ditangani_penghapusan(self):
        """Penjaga: relasi baru ke Kredensial/Dokumen/dst. HARUS ditangani `hapus_kredensial`, bukan membuat hapus gagal."""
        from apps.monitoring.models import DraftDihapus

        # DraftDihapus: penanda soft delete monitoring, CASCADE (ikut hilang bila kredensial dihapus permanen; diuji di
        # apps/monitoring/tests/test_hapus_draft_monitoring.py).
        yang_ditangani = {*MODEL_PENDUKUNG, ExportPDF, PDFBertandaTangan, DraftDihapus}
        for model in (Kredensial, Dokumen, HasilEkstraksi, KandidatDokter, VerifikasiDaftarDokter):
            for relasi in model._meta.related_objects:
                if relasi.related_model.__module__.startswith("django."):
                    continue
                with self.subTest(model=model.__name__, rujukan=relasi.related_model.__name__):
                    self.assertIn(relasi.related_model, yang_ditangani)


class HapusDraftKosongTests(SDMTestMixin, TestCase):
    def test_hapus_draft_baru(self):
        pk = self.kredensial.pk
        ringkasan = services.hapus_kredensial(pk)

        self.assertEqual(ringkasan, {"nama": "RS Alfa", "periode": 2026, "jumlah_dokumen": 0})
        self.assertFalse(Kredensial.objects.filter(pk=pk).exists())
        for model in MODEL_PENDUKUNG:
            self.assertEqual(model.objects.count(), 0, model.__name__)

    def test_faskes_dan_periode_sama_dapat_dibuat_lagi(self):
        services.hapus_kredensial(self.kredensial.pk)
        baru = services.buat_kredensial(faskes=self.faskes, periode=2026, dibuat_oleh=self.admin)
        self.assertEqual(baru.status, StatusKredensial.DRAFT)

    def test_tidak_ada_atau_sudah_dihapus(self):
        pk = self.kredensial.pk
        services.hapus_kredensial(pk)
        with self.assertRaisesMessage(services.KredensialError, "tidak ditemukan"):
            services.hapus_kredensial(pk)

    def test_kredensial_lain_tidak_tersentuh(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K777", "RS Beta"))
        sarpras_services.simpan_aspek_sarpras(lain, sarpras_min(), oleh=self.admin, lengkap=False)
        dokumen_lain = dokumen_services.upload_dokumen(kredensial=lain, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf(), oleh=self.admin)
        dokumen_services.proses_ekstraksi(dokumen_lain)

        services.hapus_kredensial(self.kredensial.pk)

        self.assertTrue(Kredensial.objects.filter(pk=lain.pk).exists())
        self.assertEqual(Dokumen.objects.filter(kredensial=lain).count(), 1)
        self.assertEqual(HasilEkstraksi.objects.filter(dokumen__kredensial=lain).count(), 1)
        self.assertEqual(LogSarpras.objects.filter(kredensial=lain).count(), 1)
        self.assertTrue(AspekSDM.objects.filter(kredensial=lain).exists())


class HapusDraftPenuhTests(SDMTestMixin, TestCase):
    """Kredensial 'Sedang diisi' dengan semua jenis jejak: dokumen berganti, ekstraksi, verifikasi, alur daftar dokter lama."""

    def siapkan(self):
        k = self.kredensial
        izin_lama = dokumen_services.upload_dokumen(kredensial=k, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf(), oleh=self.admin)
        izin = dokumen_services.upload_dokumen(
            kredensial=k, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf("baru.pdf", "baru"), oleh=self.admin
        )
        dokumen_services.proses_ekstraksi(izin_lama)
        dokumen_services.proses_ekstraksi(izin)
        dokumen_services.konfirmasi_dokumen(
            izin,
            {"nomor": "503/0001/IO/UJI/2025", "tanggal_terbit": date(2024, 12, 2), "tanggal_mulai_berlaku": date(2025, 1, 1), "tanggal_berakhir": date(2030, 12, 31)},
            oleh=self.admin,
        )
        self.upload_daftar(daftar_dokter_umum(3))
        a, b = self.kandidat()[:2]
        # gabungkan: digabung_ke merujuk kandidat lain (FK ke tabel sendiri)
        from apps.sdm import services as sdm_services

        sdm_services.gabungkan_duplikat(k, dipertahankan=a, digabung=b, oleh=self.admin)
        self.finalkan()
        sarpras_services.simpan_aspek_sarpras(k, sarpras_min(), oleh=self.admin, lengkap=False)
        aspek_lainnya_services.simpan_aspek_lainnya(k, lainnya_min(), oleh=self.admin, lengkap=False)
        k.status = StatusKredensial.IN_PROGRESS
        k.save(update_fields=["status"])
        return izin_lama, izin

    def berkas_ada(self, dokumen):
        return (Path(self.media_root) / dokumen.file.name).exists()

    def test_hapus_semua_jejak_dan_file(self):
        izin_lama, izin = self.siapkan()
        daftar = list(Dokumen.objects.filter(kredensial=self.kredensial))
        self.assertGreaterEqual(len(daftar), 3)  # 2 izin (lama diganti) + daftar dokter
        self.assertTrue(all(self.berkas_ada(d) for d in daftar))
        self.assertTrue(DokterTerverifikasi.objects.exists())
        self.assertTrue(VerifikasiDaftarDokter.objects.filter(berdasarkan__isnull=False).exists())
        self.assertTrue(KandidatDokter.objects.filter(digabung_ke__isnull=False).exists())
        self.assertTrue(LogDaftarDokter.objects.exists() and LogSarpras.objects.exists() and LogAspekLainnya.objects.exists())
        self.assertTrue(VerifikasiDokumen.objects.exists())
        jumlah = len(daftar)

        with self.captureOnCommitCallbacks(execute=True):
            ringkasan = services.hapus_kredensial(self.kredensial.pk)

        self.assertEqual(ringkasan["jumlah_dokumen"], jumlah)
        self.assertFalse(Kredensial.objects.exists())
        for model in MODEL_PENDUKUNG:
            self.assertEqual(model.objects.count(), 0, model.__name__)
        self.assertFalse(any(self.berkas_ada(d) for d in daftar))  # file di storage ikut terhapus

    def test_file_dihapus_hanya_setelah_commit(self):
        _, izin = self.siapkan()
        daftar = list(Dokumen.objects.filter(kredensial=self.kredensial))
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            services.hapus_kredensial(self.kredensial.pk)
        self.assertTrue(all(self.berkas_ada(d) for d in daftar))  # transaksi belum commit: file masih ada
        for callback in callbacks:
            callback()
        self.assertFalse(any(self.berkas_ada(d) for d in daftar))

    def test_gagal_di_tengah_membatalkan_semuanya(self):
        self.siapkan()
        sebelum = {m.__name__: m.objects.count() for m in MODEL_PENDUKUNG}
        with mock.patch.object(Kredensial, "delete", side_effect=ProtectedError("dilindungi", [self.kredensial])):
            with self.assertRaises(services.KredensialTidakBisaDihapus):
                services.hapus_kredensial(self.kredensial.pk)
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertEqual({m.__name__: m.objects.count() for m in MODEL_PENDUKUNG}, sebelum)

    def test_gagal_hapus_file_tidak_menggagalkan(self):
        self.siapkan()
        storage = Dokumen._meta.get_field("file").storage
        with mock.patch.object(type(storage), "delete", side_effect=OSError("disk")):
            with self.assertLogs("apps.kredensial.services", level="ERROR") as log:
                with self.captureOnCommitCallbacks(execute=True):
                    services.hapus_kredensial(self.kredensial.pk)
        self.assertFalse(Kredensial.objects.exists())
        self.assertIn("tidak dapat dihapus dari storage", "".join(log.output))


class SyaratHapusTests(SDMTestMixin, TestCase):
    def test_status_yang_boleh(self):
        for status in (StatusKredensial.DRAFT, StatusKredensial.IN_PROGRESS):
            with self.subTest(status=status):
                self.kredensial.status = status
                self.assertIsNone(services.alasan_tidak_bisa_dihapus(self.kredensial))

    def test_status_final_ditolak(self):
        for status in (StatusKredensial.READY_FOR_EXPORT, StatusKredensial.WAITING_SIGNED_DOCUMENT, StatusKredensial.COMPLETED):
            with self.subTest(status=status):
                Kredensial.objects.filter(pk=self.kredensial.pk).update(status=status)
                with self.assertRaises(services.KredensialTidakBisaDihapus):
                    services.hapus_kredensial(self.kredensial.pk)
                self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
@HAPUS_AKTIF
class SudahAdaPdfTests(ExportTestBase):
    def test_sudah_ada_pdf_ditolak_walau_kembali_ke_sedang_diisi(self):
        self.admin.user_permissions.add(izin_hapus())  # admin uji sudah login (ExportTestBase)
        self.lengkapi()
        self.generate()
        self.assertEqual(ExportPDF.objects.count(), 1)
        # diedit setelah PDF dibuat -> status kembali "Sedang diisi", tetapi arsip PDF tetap ada
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)

        with self.assertRaisesMessage(services.KredensialTidakBisaDihapus, "PDF resmi"):
            services.hapus_kredensial(self.kredensial.pk)

        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertEqual(ExportPDF.objects.count(), 1)
        response = self.client.get(reverse("kredensial:hapus", args=[self.kredensial.pk]))
        self.assertContains(response, "PDF resminya")
        self.assertNotContains(response, "Hapus Draft</button>")
        self.assertNotContains(self.client.get("/"), reverse("kredensial:hapus", args=[self.kredensial.pk]))


@HAPUS_AKTIF
class HapusViewTests(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("kredensial:hapus", args=[self.kredensial.pk])
        self.penghapus = penghapus()
        self.client.force_login(self.penghapus)

    def test_dashboard_menampilkan_tombol_hapus_hanya_untuk_yang_boleh(self):
        final = self.buat_kredensial(faskes=self.buat_faskes("K888", "RS Gamma"))
        Kredensial.objects.filter(pk=final.pk).update(status=StatusKredensial.COMPLETED)

        isi = self.client.get("/").content.decode()

        self.assertIn(f'href="{self.url}"', isi)
        self.assertNotIn(reverse("kredensial:hapus", args=[final.pk]), isi)

    def test_get_menampilkan_konfirmasi_tanpa_menghapus(self):
        response = self.client.get(self.url)
        self.assertContains(response, "permanen")
        self.assertContains(response, "Hapus Draft</button>")
        self.assertContains(response, "RS Alfa")
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    def test_post_menghapus_dan_kembali_ke_dashboard_dengan_pesan(self):
        response = self.client.post(self.url, follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("kredensial:dashboard"), 302)])
        self.assertTrue(any("berhasil dihapus" in m for m in pesan(response)))
        self.assertFalse(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertNotContains(response, "RS Alfa</a>")

    def test_post_kredensial_final_ditolak_dengan_pesan(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.COMPLETED)
        response = self.client.post(self.url, follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("kredensial:detail", args=[self.kredensial.pk]), 302)])
        self.assertTrue(any("tidak dapat dihapus" in m for m in pesan(response)))
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    def test_kredensial_tidak_ada_404(self):
        url = reverse("kredensial:hapus", args=[self.kredensial.pk + 999])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_post_ulang_setelah_dihapus_bukan_500(self):
        self.client.post(self.url)
        self.assertEqual(self.client.post(self.url).status_code, 404)

    def test_post_wajib_csrf(self):
        klien = Client(enforce_csrf_checks=True)
        klien.force_login(self.penghapus)
        self.assertEqual(klien.post(self.url).status_code, 403)
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())


class SaklarHapusTests(SDMTestMixin, TestCase):
    """HAPUS_KREDENSIAL_AKTIF: default MATI, diperiksa di server (GET dan POST), bukan hanya menyembunyikan tombol."""

    def setUp(self):
        super().setUp()
        self.url = reverse("kredensial:hapus", args=[self.kredensial.pk])

    def assert_tidak_terhapus(self):
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertTrue(AspekSDM.objects.filter(kredensial=self.kredensial).exists())

    def test_nilai_environment_hanya_aktif_bila_eksplisit(self):
        def aktif(**env):
            with mock.patch.dict(os.environ, env):
                if not env:
                    os.environ.pop("HAPUS_KREDENSIAL_AKTIF", None)
                return env_bool("HAPUS_KREDENSIAL_AKTIF", default=False)

        self.assertFalse(aktif())  # tidak diset
        for nilai in ("", "0", "false", "False", "no", "off", "  ", "aktif", "2"):
            with self.subTest(nilai=nilai):
                self.assertFalse(aktif(HAPUS_KREDENSIAL_AKTIF=nilai))
        for nilai in ("1", "true", "True", "yes", "on", " TRUE "):
            with self.subTest(nilai=nilai):
                self.assertTrue(aktif(HAPUS_KREDENSIAL_AKTIF=nilai))

    def test_default_pengaturan_mati(self):
        """Tanpa override, saklar False selama environment test tidak mengaktifkannya (default kode = False)."""
        if os.environ.get("HAPUS_KREDENSIAL_AKTIF"):
            self.skipTest("environment test sengaja mengisi saklar")
        self.assertIs(settings.HAPUS_KREDENSIAL_AKTIF, False)
        self.assertEqual(self.client.get(self.url).status_code, 404)  # tanpa override_settings sama sekali
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assert_tidak_terhapus()

    @override_settings(HAPUS_KREDENSIAL_AKTIF=False)
    def test_saklar_mati_get_dan_post_404(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, follow=True).status_code, 404)
        self.assert_tidak_terhapus()

    @override_settings(HAPUS_KREDENSIAL_AKTIF=False)
    def test_post_dengan_csrf_valid_tetap_404_saat_mati(self):
        klien = Client(enforce_csrf_checks=True)
        klien.cookies["csrftoken"] = "a" * 32
        response = klien.post(self.url, {"csrfmiddlewaretoken": "a" * 32}, HTTP_X_CSRFTOKEN="a" * 32)
        self.assertIn(response.status_code, (403, 404))  # CSRF palsu ditolak; yang pasti tidak terhapus
        self.assert_tidak_terhapus()

    @override_settings(HAPUS_KREDENSIAL_AKTIF=False)
    def test_tombol_tidak_tampil_saat_mati(self):
        isi = self.client.get("/").content.decode()
        self.assertNotIn(self.url, isi)
        self.assertNotIn("/hapus/", isi)

    @override_settings(HAPUS_KREDENSIAL_AKTIF=False)
    def test_service_tidak_dipanggil_saat_mati(self):
        with mock.patch.object(services, "hapus_kredensial") as hapus:
            self.client.post(self.url)
        hapus.assert_not_called()

    @HAPUS_AKTIF
    def test_saklar_hidup_alur_normal_berjalan(self):
        self.client.force_login(penghapus())
        self.assertContains(self.client.get("/"), f'href="{self.url}"')
        self.assertContains(self.client.get(self.url), "Hapus Draft</button>")
        self.client.post(self.url)
        self.assertFalse(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    @HAPUS_AKTIF
    def test_saklar_hidup_tetap_menolak_final(self):
        self.client.force_login(penghapus())
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.COMPLETED)
        self.client.post(self.url)
        self.assert_tidak_terhapus()

    def test_tidak_ada_rute_hapus_lain(self):
        """Satu-satunya rute bernama/berpola hapus untuk kredensial adalah `kredensial:hapus` (view-nya memeriksa saklar)."""
        from django.urls import URLPattern, URLResolver, get_resolver

        def telusuri(pola, awalan=""):
            for p in pola:
                if isinstance(p, URLResolver):
                    yield from telusuri(p.url_patterns, awalan + str(p.pattern))
                elif isinstance(p, URLPattern):
                    yield awalan + str(p.pattern), getattr(p.callback, "view_class", None), p.name

        kena = [
            (rute, kelas, nama)
            for rute, kelas, nama in telusuri(get_resolver().url_patterns)
            if any(k in f"{rute} {nama}".lower() for k in ("hapus", "delete", "destroy", "remove"))
        ]
        self.assertEqual([(r, n) for r, _, n in kena if "kredensial" in r and "kandidat" not in r], [("kredensial/<int:pk>/hapus/", "hapus")], kena)
        # Pengecualian: `sdm/kandidat/<id>/hapus/` hanya menandai kandidat dokter "bukan dokter" (baris tetap ada, dapat dipulihkan).
        for rute, kelas, nama in kena:
            if nama == "hapus" and "kredensial/<int:pk>/hapus/" == rute:
                self.assertTrue(issubclass(kelas, HapusKredensialView))


class SaklarEfektifDanAksesTests(SDMTestMixin, TestCase):
    """Hapus efektif = HAPUS_KREDENSIAL_AKTIF AND AUTH_WAJIB; saat efektif aktif pun hanya pengguna berizin."""

    def setUp(self):
        super().setUp()
        self.url = reverse("kredensial:hapus", args=[self.kredensial.pk])

    def assert_tidak_terhapus(self):
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertTrue(AspekSDM.objects.filter(kredensial=self.kredensial).exists())

    def assert_ditolak(self, kode, client=None):
        client = client or self.client
        with mock.patch.object(services, "hapus_kredensial") as hapus:
            self.assertEqual(client.get(self.url).status_code, kode)
            self.assertEqual(client.post(self.url).status_code, kode)
        hapus.assert_not_called()
        self.assertNotIn("/hapus/", client.get("/").content.decode())
        self.assert_tidak_terhapus()

    def test_matriks_saklar_dan_auth_wajib(self):
        """Pengguna BERIZIN sekalipun: selain kombinasi True/True fitur mati (404, tanpa tombol)."""
        user = penghapus()
        for auth_wajib in (False, True):
            for saklar in (False, True):
                with self.subTest(auth_wajib=auth_wajib, saklar=saklar):
                    with override_settings(AUTH_WAJIB=auth_wajib, HAPUS_KREDENSIAL_AKTIF=saklar):
                        self.client.force_login(user)
                        self.assertIs(services.hapus_aktif(), auth_wajib and saklar)
                        self.assertIs(services.boleh_menghapus(user), auth_wajib and saklar)
                        if not (auth_wajib and saklar):
                            self.assert_ditolak(404)
        with HAPUS_AKTIF:  # hanya kombinasi True/True yang benar-benar menghapus
            self.client.force_login(user)
            self.assertContains(self.client.get("/"), f'href="{self.url}"')
            self.assertRedirects(self.client.post(self.url), reverse("kredensial:dashboard"), fetch_redirect_response=False)
        self.assertFalse(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    @override_settings(HAPUS_KREDENSIAL_AKTIF=True, AUTH_WAJIB=False)
    def test_saklar_hidup_tanpa_login_wajib_tetap_mati(self):
        """Konfigurasi Production saat ini (tanpa login) + saklar diisi True: tetap 404 untuk siapa pun."""
        self.assertFalse(services.hapus_aktif())
        self.assert_ditolak(404)

    @HAPUS_AKTIF
    def test_anonim_diarahkan_ke_login_dan_tidak_menghapus(self):
        with mock.patch.object(services, "hapus_kredensial") as hapus:
            for response in (self.client.get(self.url), self.client.post(self.url)):
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(reverse("accounts:masuk")))
        hapus.assert_not_called()
        self.assert_tidak_terhapus()

    @HAPUS_AKTIF
    def test_anonim_ditolak_view_walau_penjaga_login_terlewati(self):
        """Lapis kedua: view sendiri menolak pengguna anonim (tidak bergantung pada middleware login)."""
        request = RequestFactory().post(self.url)
        request.user = AnonymousUser()
        with self.assertRaises(PermissionDenied):
            HapusKredensialView.as_view()(request, pk=self.kredensial.pk)
        self.assert_tidak_terhapus()

    @HAPUS_AKTIF
    def test_login_tanpa_izin_403(self):
        """Pengguna login Google biasa (bukan staff, tanpa izin) maupun staff tanpa izin: ditolak."""
        for nama, kwargs in (("biasa", {}), ("staf", {"is_staff": True})):
            with self.subTest(nama):
                user = get_user_model().objects.create_user(nama, password="x", **kwargs)
                self.client.force_login(user)
                self.assertFalse(services.boleh_menghapus(user))
                self.assert_ditolak(403)

    @HAPUS_AKTIF
    def test_izin_lewat_grup_berlaku(self):
        grup = Group.objects.create(name="Penghapus kredensial (uji)")
        grup.permissions.add(izin_hapus())
        user = get_user_model().objects.create_user("anggota", password="x")
        user.groups.add(grup)
        self.client.force_login(user)
        self.assertContains(self.client.get(self.url), "Hapus Draft</button>")

    @HAPUS_AKTIF
    def test_pengguna_nonaktif_atau_anonim_tidak_boleh(self):
        self.assertFalse(services.boleh_menghapus(penghapus("nonaktif", is_active=False)))
        self.assertFalse(services.boleh_menghapus(AnonymousUser()))
        self.assertFalse(services.boleh_menghapus(None))

    @HAPUS_AKTIF
    def test_berizin_tetap_wajib_csrf_dan_status_final_tetap_ditolak(self):
        klien = Client(enforce_csrf_checks=True)
        klien.force_login(penghapus())
        self.assertEqual(klien.post(self.url).status_code, 403)
        self.assert_tidak_terhapus()
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.COMPLETED)
        self.client.force_login(penghapus("lain"))
        self.assertRedirects(
            self.client.post(self.url), reverse("kredensial:detail", args=[self.kredensial.pk]), fetch_redirect_response=False
        )
        self.assert_tidak_terhapus()


class KonflikKonkurensiHapusTests(SDMTestMixin, TestCase):
    """Penanganan galat database saat hapus (simulasi SQLSTATE; perilaku nyata PostgreSQL di test_hapus_konkurensi)."""

    def test_deadlock_dan_serialization_failure_menjadi_pesan_coba_lagi(self):
        sebelum = {m.__name__: m.objects.count() for m in MODEL_PENDUKUNG}
        for kode in ("40P01", "40001"):
            with self.subTest(sqlstate=kode):
                with mock.patch.object(services, "_hapus_isian_dan_jejak", side_effect=galat_db(kode)):
                    with self.assertLogs("apps.kredensial.services", level="WARNING") as log:
                        with self.assertRaisesMessage(services.KredensialTidakBisaDihapus, "Silakan coba lagi"):
                            services.hapus_kredensial(self.kredensial.pk)
                self.assertIn(f"SQLSTATE {kode}", "".join(log.output))  # deadlock tidak disembunyikan
                self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
                self.assertEqual({m.__name__: m.objects.count() for m in MODEL_PENDUKUNG}, sebelum)

    def test_galat_database_lain_tidak_dianggap_konflik(self):
        for kode in (None, "XX000", "23503", "53300"):
            with self.subTest(sqlstate=kode):
                galat = galat_db(kode) if kode else DatabaseError("galat lain")
                with mock.patch.object(services, "_hapus_isian_dan_jejak", side_effect=galat):
                    with self.assertRaises(DatabaseError) as ctx:
                        services.hapus_kredensial(self.kredensial.pk)
                self.assertIs(ctx.exception, galat)  # diteruskan apa adanya, bukan "coba lagi"
                self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    @HAPUS_AKTIF
    def test_view_konflik_redirect_dengan_pesan_bukan_500(self):
        self.client.force_login(penghapus())
        url = reverse("kredensial:hapus", args=[self.kredensial.pk])
        with mock.patch.object(services, "_hapus_isian_dan_jejak", side_effect=galat_db("40P01")):
            response = self.client.post(url, follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("kredensial:detail", args=[self.kredensial.pk]), 302)])
        self.assertTrue(any("Silakan coba lagi" in m for m in pesan(response)))
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
