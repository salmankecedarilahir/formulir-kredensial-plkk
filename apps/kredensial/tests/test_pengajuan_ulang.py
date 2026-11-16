"""Pengajuan ulang: faskes + periode yang sudah memiliki kredensial tetap dapat diajukan lagi (pengajuan baru terpisah).

Yang dijaga: pengajuan lama (isian, dokumen + file, nilai, export PDF, PDF bertanda tangan) tidak berubah sedikit pun;
pengajuan baru adalah draft kosong ber-ID dan bernomor sendiri; kepemilikan per browser tetap melindungi pengajuan lama
(membuat ulang tidak memberi akses ke pengajuan browser lain); periode tetap hanya 2027. Semua data fiktif; storage di
folder temporary. Skenario balapan memakai PostgreSQL lokal/scratch (di SQLite di-skip).
"""

import hashlib
import re
from unittest import mock, skipUnless

from django.apps import apps as django_apps
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.documents.models import Dokumen, JenisDokumen
from apps.documents.tests.fixtures import unggah_bukti
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.export_pdf.tests.base import TEMPLATE_ADA, ExportTestBase
from apps.kredensial import pemilik, review, services
from apps.kredensial.models import PERIODE_KREDENSIAL_BARU, IdentitasPLKK, Kredensial, StatusKredensial
from apps.kredensial.tests.base import DataUjiMixin
from apps.kredensial.tests.test_hapus_konkurensi import Jeda, _RaceBase
from apps.kredensial.tests.test_pemilik_browser import PER_BROWSER, PemilikBase, rute_kredensial, url_untuk
from apps.pratama.models import FormulirPratama

POSTGRESQL = connection.vendor == "postgresql"
PERIODE = PERIODE_KREDENSIAL_BARU


def _model_terkait():
    """(model, lookup) semua model yang merujuk satu kredensial, langsung atau lewat dokumen/export (dibaca dari registry)."""
    hasil = []
    for model in django_apps.get_models():
        nama = {f.name: f for f in model._meta.get_fields() if getattr(f, "many_to_one", False) or getattr(f, "one_to_one", False)}
        for field, lookup in (("kredensial", "kredensial"), ("dokumen", "dokumen__kredensial"), ("export", "export__kredensial")):
            f = nama.get(field)
            if f is not None and getattr(f, "concrete", False) and f.related_model is not None:
                hasil.append((model, lookup))
                break
    return hasil


def potret(kredensial_pk):
    """Seluruh baris yang merujuk kredensial + isi (SHA-256) setiap file yang dirujuknya + hasil penilaian."""
    k = Kredensial.objects.get(pk=kredensial_pk)
    baris = {"kredensial": Kredensial.objects.filter(pk=kredensial_pk).values().get()}
    for model, lookup in _model_terkait():
        baris[model._meta.label] = list(model.objects.filter(**{lookup: kredensial_pk}).order_by("pk").values())
    file = {}
    for model in (Dokumen, ExportPDF, PDFBertandaTangan):
        lookup = {Dokumen: "kredensial", ExportPDF: "kredensial", PDFBertandaTangan: "export__kredensial"}[model]
        for obj in model.objects.filter(**{lookup: kredensial_pk}):
            with obj.file.open("rb") as f:
                file[obj.file.name] = hashlib.sha256(f.read()).hexdigest()
    hasil = review.susun_review(k).hasil
    nilai = (hasil.is_final, hasil.total, str(hasil.persentase_exact), hasil.kategori)
    return baris, file, nilai


def isi_pengajuan_dibuat(pk):
    """Ringkasan isi pengajuan yang baru dibuat (harus kosong: tidak menyalin pengajuan lain)."""
    return {
        "dokumen": Dokumen.objects.filter(kredensial_id=pk).count(),
        "export": ExportPDF.objects.filter(kredensial_id=pk).count(),
        "identitas_kosong": IdentitasPLKK.objects.get(kredensial_id=pk).field_kosong() == list(IdentitasPLKK.FIELD_WAJIB),
    }


# ---------------------------------------------------------------------------------------------------------------------
# Layanan + aturan nomor (SQLite dan PostgreSQL)
# ---------------------------------------------------------------------------------------------------------------------


class NomorPengajuanTests(DataUjiMixin, TestCase):
    def buat(self, **kwargs):
        return services.buat_kredensial(faskes=self.faskes, periode=PERIODE, dibuat_oleh=self.admin, **kwargs)

    def test_pengajuan_pertama_kedua_ketiga_bernomor_dan_ber_id_unik(self):
        daftar = [self.buat() for _ in range(3)]
        self.assertEqual([k.versi for k in daftar], [1, 2, 3])
        self.assertEqual(len({k.pk for k in daftar}), 3)
        self.assertEqual({(k.faskes_id, k.periode) for k in daftar}, {(self.faskes.pk, PERIODE)})
        for k in daftar:
            self.assertEqual(isi_pengajuan_dibuat(k.pk), {"dokumen": 0, "export": 0, "identitas_kosong": True})

    def test_pembuatan_beruntun_banyak_tidak_bentrok(self):
        daftar = [self.buat() for _ in range(12)]
        self.assertEqual(sorted(k.versi for k in daftar), list(range(1, 13)))

    def test_nomor_mengikuti_data_lama_termasuk_nomor_ganda_dari_migrasi_0002(self):
        # Kredensial ganda lama diberi versi 1, 2 oleh migrasi 0002; pengajuan baru melanjutkan nomornya.
        Kredensial.objects.create(faskes=self.faskes, periode=PERIODE, versi=1)
        Kredensial.objects.create(faskes=self.faskes, periode=PERIODE, versi=2)
        self.assertEqual(self.buat().versi, 3)

    def test_periode_dan_faskes_lain_bernomor_sendiri(self):
        lain = self.buat_faskes("K002", "RS Beta")
        self.buat()
        self.buat()
        self.assertEqual(services.buat_kredensial(faskes=lain, periode=PERIODE).versi, 1)
        self.assertEqual(services.buat_kredensial(faskes=self.faskes, periode=PERIODE - 1).versi, 1)

    def test_nomor_tertinggi_yang_dihapus_dapat_dipakai_lagi_tetapi_id_tidak(self):
        pertama, kedua = self.buat(), self.buat()
        pk_kedua = kedua.pk
        Kredensial.objects.filter(pk=pk_kedua).delete()  # setara Hapus Draft (draft tanpa export)
        ketiga = self.buat()
        self.assertEqual((pertama.versi, ketiga.versi), (1, 2))
        self.assertNotEqual(ketiga.pk, pk_kedua)

    def test_pengajuan_baru_tidak_mewarisi_kepemilikan_atau_pembuat(self):
        a = self.buat(pemilik_browser="a" * 64)
        b = services.buat_kredensial(faskes=self.faskes, periode=PERIODE, pemilik_browser="b" * 64)
        a.refresh_from_db()
        self.assertEqual((a.pemilik_browser, a.dibuat_oleh), ("a" * 64, self.admin))
        self.assertEqual((b.pemilik_browser, b.dibuat_oleh), ("b" * 64, None))

    def test_faskes_bukan_rs_tetap_ditolak_walau_sudah_ada_pengajuan(self):
        from apps.faskes.models import ScopeRumahSakit

        self.buat()
        self.faskes.scope_rumah_sakit = ScopeRumahSakit.NON_RUMAH_SAKIT
        self.faskes.save(update_fields=["scope_rumah_sakit"])
        with self.assertRaises(services.FaskesTidakEligible):
            self.buat()
        self.assertEqual(Kredensial.objects.count(), 1)


class FormulirPengajuanUlangTests(DataUjiMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse("kredensial:baru")

    def kirim(self, **ubah):
        data = {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "periode": PERIODE, **ubah}
        return self.client.post(self.url, data)

    def test_halaman_tidak_lagi_memuat_larangan(self):
        self.kirim()
        r = self.kirim()
        self.assertEqual(r.status_code, 302)
        isi = self.client.get(r.url).content.decode()
        self.assertIn("pengajuan ke-2", isi)
        for kalimat in ("Pembuatan revisi belum tersedia", "dibuat dari browser lain", "sudah ada (versi"):
            self.assertNotIn(kalimat, isi)

    def test_pesan_hanya_muncul_untuk_pengajuan_ulang(self):
        r = self.kirim()
        self.assertNotIn("sudah pernah diajukan", self.client.get(r.url).content.decode())

    def test_periode_tidak_valid_tetap_ditolak_walau_faskes_sudah_pernah_diajukan(self):
        self.kirim()
        for periode in (PERIODE - 1, PERIODE + 1, 1990, "abc"):
            with self.subTest(periode=periode):
                r = self.kirim(periode=periode)
                self.assertEqual(r.status_code, 200)
                self.assertIn("periode", r.context["form"].errors)
        self.assertEqual(Kredensial.objects.count(), 1)
        self.assertEqual(Kredensial.objects.get().periode, PERIODE)

    def test_faskes_dari_kantor_lain_tetap_ditolak(self):
        from apps.faskes.models import KantorCabang

        kantor_lain = KantorCabang.objects.create(wilayah=self.jakarta, nama="KANTOR LAIN UJI")
        self.kirim()
        r = self.kirim(kantor=kantor_lain.pk)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Kredensial.objects.count(), 1)

    def test_csrf_tetap_diperiksa(self):
        klien = Client(enforce_csrf_checks=True)
        klien.force_login(self.admin)
        r = klien.post(self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "periode": PERIODE})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Kredensial.objects.exists())


# ---------------------------------------------------------------------------------------------------------------------
# Pengajuan lama yang sudah lengkap (dokumen, nilai, export, PDF bertanda tangan) tidak berubah
# ---------------------------------------------------------------------------------------------------------------------


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class DataLamaTetapUtuhTests(ExportTestBase):
    def buat_kredensial(self, faskes=None, periode=PERIODE):
        return super().buat_kredensial(faskes=faskes, periode=periode)

    def setUp(self):
        super().setUp()
        self.lengkapi()
        self.v1 = self.export()
        self.assertEqual(self.upload_ttd().status_code, 302)
        self.assertEqual(self.segar().status, StatusKredensial.COMPLETED)
        self.sebelum = potret(self.kredensial.pk)

    def ajukan_ulang(self):
        r = self.client.post(
            reverse("kredensial:baru"),
            {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "periode": PERIODE},
        )
        self.assertEqual(r.status_code, 302)
        return Kredensial.objects.order_by("-pk").first()

    def test_pengajuan_kedua_dan_ketiga_tidak_mengubah_pengajuan_lama(self):
        kedua, ketiga = self.ajukan_ulang(), self.ajukan_ulang()
        self.assertEqual([kedua.versi, ketiga.versi], [2, 3])
        self.assertEqual(potret(self.kredensial.pk), self.sebelum)
        _, file_lama, nilai = self.sebelum
        self.assertTrue(nilai[0])  # nilai final lama tetap final, sama persis
        self.assertGreaterEqual(len(file_lama), 3)  # dokumen + export + PDF bertanda tangan ikut diperiksa
        for baru in (kedua, ketiga):
            self.assertEqual(isi_pengajuan_dibuat(baru.pk), {"dokumen": 0, "export": 0, "identitas_kosong": True})
            self.assertEqual(baru.status, StatusKredensial.DRAFT)
            self.assertFalse(review.susun_review(baru).hasil.is_final)

    def test_upload_pada_pengajuan_baru_tidak_menimpa_berkas_lama(self):
        baru = self.ajukan_ulang()
        unggah_bukti(baru, JenisDokumen.NPWP, oleh=self.admin)
        dok_baru = Dokumen.objects.get(kredensial=baru)
        _, file_lama, _ = self.sebelum
        self.assertNotIn(dok_baru.file.name, file_lama)
        self.assertEqual(potret(self.kredensial.pk), self.sebelum)

    def test_pdf_lama_tetap_dapat_diunduh_dan_export_ulang_sah(self):
        self.ajukan_ulang()
        unduh = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, 1]))
        self.assertEqual(unduh.status_code, 200)
        isi = b"".join(unduh.streaming_content)
        self.assertEqual(hashlib.sha256(isi).hexdigest(), self.v1.sha256)
        unduh.close()
        # Export ulang pengajuan lama (versi export berikutnya) tetap dihitung dari data pengajuan lama saja.
        v2 = self.export()
        self.assertEqual((v2.versi, v2.kategori, v2.persentase_tampil), (2, self.v1.kategori, self.v1.persentase_tampil))
        self.assertEqual(ExportPDF.objects.filter(kredensial=self.kredensial).count(), 2)


# ---------------------------------------------------------------------------------------------------------------------
# Kepemilikan per browser (mode tanpa login, saklar Production)
# ---------------------------------------------------------------------------------------------------------------------


@override_settings(**PER_BROWSER)
class LintasBrowserPengajuanUlangTests(PemilikBase):
    def test_browser_b_dapat_mengajukan_ulang_tanpa_akses_ke_pengajuan_a(self):
        r = self.buat(self.a, self.rs)
        self.assertEqual(r.status_code, 302)
        draft_a = Kredensial.objects.get(faskes=self.rs)
        self.a.post(reverse("kredensial:identitas", args=[draft_a.pk]), {"aksi": "simpan_draft", "plkk-email": "a@example.test"})
        sebelum_a = potret(draft_a.pk)

        r = self.buat(self.b, self.rs)
        self.assertEqual(r.status_code, 302)
        draft_b = Kredensial.objects.get(faskes=self.rs, versi=2)
        self.assertRedirects(r, reverse("kredensial:identitas", args=[draft_b.pk]), fetch_redirect_response=False)
        self.assertNotEqual(draft_b.pemilik_browser, draft_a.pemilik_browser)
        self.assertEqual(draft_b.pemilik_browser, pemilik.hash_token(r.cookies[pemilik.NAMA_COOKIE].value))

        # Halaman tujuan B: pesan informasi tanpa ID/tautan/isian milik A.
        isi_b = self.b.get(r.url).content.decode()
        self.assertIn("sudah pernah diajukan", isi_b)
        self.assertNotIn(reverse("kredensial:detail", args=[draft_a.pk]), isi_b)
        self.assertNotIn("a@example.test", isi_b)

        # B tidak dapat membuka pengajuan A lewat ROUTE APA PUN (GET/POST), A tetap dapat membuka miliknya.
        for nama, route in rute_kredensial():
            url = url_untuk(nama, route, draft_a.pk)
            for metode in ("get", "post"):
                with self.subTest(url=url, metode=metode):
                    self.assertEqual(getattr(self.b, metode)(url).status_code, 404)
        self.assertEqual(self.a.get(reverse("kredensial:detail", args=[draft_a.pk])).status_code, 200)
        self.assertEqual(self.a.get(reverse("kredensial:detail", args=[draft_b.pk])).status_code, 404)

        # Dashboard: masing-masing hanya miliknya.
        self.assertEqual([k.pk for k in self.dashboard(self.a).context["kredensial_terbaru"]], [draft_a.pk])
        self.assertEqual([k.pk for k in self.dashboard(self.b).context["kredensial_terbaru"]], [draft_b.pk])
        # Pengajuan A tidak berubah (termasuk pemiliknya).
        self.assertEqual(potret(draft_a.pk), sebelum_a)

    def test_tanpa_cookie_cookie_rusak_dan_browser_baru_tetap_dapat_mengajukan(self):
        self.buat(self.a, self.rs)
        rusak = Client()
        rusak.cookies[pemilik.NAMA_COOKIE] = "bukan-token"
        palsu = Client()
        palsu.cookies[pemilik.NAMA_COOKIE] = Kredensial.objects.get(faskes=self.rs).pemilik_browser[:43]
        for klien in (Client(), rusak, palsu):
            with self.subTest(klien=klien):
                self.assertEqual(self.buat(klien, self.rs).status_code, 302)
        daftar = list(Kredensial.objects.filter(faskes=self.rs).order_by("versi"))
        self.assertEqual([k.versi for k in daftar], [1, 2, 3, 4])
        self.assertEqual(len({k.pemilik_browser for k in daftar}), 4)  # tidak ada yang mewarisi pemilik lain

    def test_pratama_dan_faskes_baru_dapat_diajukan_ulang_dari_browser_lain(self):
        self.assertEqual(self.buat(self.a, self.klinik).status_code, 302)
        r = self.buat(self.b, self.klinik)
        k_b = Kredensial.objects.get(faskes=self.klinik, versi=2)
        self.assertRedirects(r, reverse("pratama:formulir", args=[k_b.pk]), fetch_redirect_response=False)
        self.assertEqual(FormulirPratama.objects.filter(kredensial__faskes=self.klinik).count(), 2)
        k_a = Kredensial.objects.get(faskes=self.klinik, versi=1)
        self.assertEqual(self.b.get(reverse("pratama:formulir", args=[k_a.pk])).status_code, 404)

        isian = dict(nama_faskes_baru="Klinik Pengajuan Ulang Fiktif", jenis_faskes_baru="KLINIK", formulir_faskes_baru="PRATAMA")
        self.assertEqual(self.buat(self.a, None, **isian).status_code, 302)
        self.assertEqual(self.buat(self.b, None, **isian).status_code, 302)
        baru = Kredensial.objects.filter(dasar_formulir="FASKES_BARU").order_by("versi")
        self.assertEqual([k.versi for k in baru], [1, 2])
        self.assertEqual(len({k.faskes_id for k in baru}), 1)  # satu entri faskes baru, tidak ada duplikat master
        self.assertNotEqual(baru[0].pemilik_browser, baru[1].pemilik_browser)

    def test_respons_pembuatan_tidak_membocorkan_keberadaan_pengajuan_lain(self):
        """Halaman formulir (GET) sama persis, ada atau tidak ada pengajuan lain untuk faskes itu."""
        def halaman():
            isi = self.b.get(reverse("kredensial:baru")).content.decode()
            return re.sub(r'name="csrfmiddlewaretoken" value="[^"]+"', "", isi)  # token CSRF acak per respons

        kosong = halaman()
        self.buat(self.a, self.rs)
        self.assertEqual(halaman(), kosong)


# ---------------------------------------------------------------------------------------------------------------------
# Balapan nyata (PostgreSQL lokal/scratch)
# ---------------------------------------------------------------------------------------------------------------------


@skipUnless(POSTGRESQL, "race condition hanya bermakna pada PostgreSQL (penguncian baris)")
@override_settings(**PER_BROWSER)
class PengajuanBersamaanTests(TransactionTestCase):
    jalankan = _RaceBase.jalankan
    menunggu_lock = _RaceBase.menunggu_lock
    tunggu = _RaceBase.tunggu

    def setUp(self):
        from apps.accounts.aktor import get_system_actor
        from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, Wilayah

        super().setUp()
        get_system_actor()
        self.hasil = {}
        self.w = Wilayah.objects.create(nama="WILAYAH BALAPAN SINTETIS")
        self.kantor = KantorCabang.objects.create(wilayah=self.w, nama="KANTOR BALAPAN SINTETIS")
        self.rs = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="RACE-1", nama_faskes="RS BALAPAN SINTETIS",
                                        jenis_faskes=JenisFaskes.RUMAH_SAKIT)

    def tearDown(self):
        with connection.cursor() as c:
            c.execute(
                "select count(*) from pg_stat_activity where datname = current_database() "
                "and state like 'idle in transaction%%' and pid <> pg_backend_pid()"
            )
            self.assertEqual(c.fetchone()[0], 0, "ada transaksi menggantung")
        super().tearDown()

    def post(self, nama):
        data = dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=self.rs.pk, periode=PERIODE)
        klien = Client(raise_request_exception=False)
        return self.jalankan(nama, lambda: klien.post(reverse("kredensial:baru"), data))

    def test_dua_browser_bersamaan_menunggu_kunci_faskes_lalu_bernomor_1_dan_2(self):
        jeda = Jeda("a")
        with mock.patch.object(services, "nomor_pengajuan_berikutnya", jeda.fungsi(services.nomor_pengajuan_berikutnya)):
            a = self.post("a")
            self.assertTrue(jeda.masuk.wait(15), "request a tidak sampai titik jeda")
            b = self.post("b")
            self.assertTrue(self.menunggu_lock(), "request b seharusnya menunggu kunci baris faskes")
            jeda.lanjut.set()
            self.tunggu(a, b)
        status = {n: getattr(r, "status_code", repr(r)) for n, r in self.hasil.items()}
        self.assertEqual(status, {"a": 302, "b": 302}, status)
        daftar = list(Kredensial.objects.filter(faskes=self.rs).order_by("versi"))
        self.assertEqual([k.versi for k in daftar], [1, 2])
        self.assertEqual(len({k.pemilik_browser for k in daftar}), 2)
        self.assertEqual(IdentitasPLKK.objects.filter(kredensial__faskes=self.rs).count(), 2)

    def test_banyak_pengiriman_serentak_tanpa_500_dan_tanpa_nomor_ganda(self):
        from threading import Barrier

        jumlah = 6
        pagar = Barrier(jumlah)
        utas = []
        for i in range(jumlah):
            data = dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=self.rs.pk, periode=PERIODE)

            def kirim(data=data):
                klien = Client(raise_request_exception=False)
                pagar.wait(15)
                return klien.post(reverse("kredensial:baru"), data)

            utas.append(self.jalankan(f"t{i}", kirim))
        self.tunggu(*utas)
        status = sorted(getattr(r, "status_code", repr(r)) for r in self.hasil.values())
        self.assertEqual(status, [302] * jumlah, self.hasil)
        self.assertEqual(sorted(Kredensial.objects.filter(faskes=self.rs).values_list("versi", flat=True)), list(range(1, jumlah + 1)))
