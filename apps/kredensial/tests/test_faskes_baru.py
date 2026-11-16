"""Faskes baru / tidak ada di daftar (ALUR B) dan regresi routing otomatis faskes master (ALUR A). Data uji fiktif.

Konfigurasi meniru Production saat ini (tiga saklar Pratama/routing hidup, tanpa login) + FASKES_BARU_AKTIF.
"""

import hashlib
import json
import re
from unittest import mock

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.faskes import faskes_baru
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, ScopeRumahSakit, SumberFaskes, Wilayah
from apps.kredensial import services
from apps.kredensial.models import AspekLegalitas, IdentitasPLKK, Kredensial
from apps.kredensial.tests.base import IDENTITAS_LENGKAP
from apps.pratama import katalog
from apps.pratama.models import FormulirPratama
from apps.pratama.tests.test_pratama import dokumen_lengkap, jawaban_max

PRODUCTION = dict(
    KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, ROUTING_NAMA_FASKES_AKTIF=True, AUTH_WAJIB=False,
    FASKES_BARU_AKTIF=True,
)


def digest(queryset):
    baris = list(queryset.order_by("pk").values())
    return hashlib.sha256(json.dumps(baris, default=str, sort_keys=True).encode()).hexdigest()


class FaskesBaruBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = Wilayah.objects.create(nama="WILAYAH SINTETIS")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.w, nama="KANTOR SINTETIS")
        cls.kantor_lain = KantorCabang.objects.create(wilayah=cls.w, nama="KANTOR SINTETIS DUA")
        cls.w_lain = Wilayah.objects.create(nama="WILAYAH SINTETIS LAIN")
        cls.kantor_wilayah_lain = KantorCabang.objects.create(wilayah=cls.w_lain, nama="KANTOR LUAR")

        def f(kode, nama, jenis=JenisFaskes.BELUM_DIVERIFIKASI):
            return Faskes.objects.create(wilayah=cls.w, kantor=cls.kantor, kode_faskes=kode, nama_faskes=nama, jenis_faskes=jenis)

        cls.rs = f("SIN-0001", "RS SINTETIS ALFA", JenisFaskes.RUMAH_SAKIT)
        cls.klinik = f("SIN-0002", "KLINIK SINTETIS BETA", JenisFaskes.KLINIK)
        cls.puskesmas = f("SIN-0003", "PUSKESMAS SINTETIS GAMA", JenisFaskes.PUSKESMAS)
        cls.nama_rs = f("SIN-0004", "RSUD SINTETIS KOTA")  # belum diverifikasi: routing dari nama
        cls.nama_klinik = f("SIN-0005", "KLINIK UTAMA SINTETIS ZETA")

    def url(self):
        return reverse("kredensial:baru")

    def data_baru(self, **ubah):
        data = dict(
            wilayah=self.w.pk, kantor=self.kantor.pk, faskes=faskes_baru.NILAI_PILIHAN, periode=2027,
            nama_faskes_baru="Klinik Sehat Sentosa", jenis_faskes_baru="KLINIK", formulir_faskes_baru="PRATAMA",
        )
        data.update(ubah)
        return data  # tanpa kode_faskes: pada mode faskes baru kolom kode tidak ada (nonaktif, tidak terkirim)

    def buat_baru(self, nama="Klinik Sehat Sentosa", jenis="KLINIK", formulir="PRATAMA", periode=2027, **kw):
        kw.setdefault("kantor", self.kantor)
        return services.buat_kredensial_faskes_baru(nama=nama, jenis=jenis, formulir=formulir, periode=periode, **kw)

    def post_baru(self, **ubah):
        return self.client.post(self.url(), self.data_baru(**ubah))

    def post_dengan_konfirmasi(self, **ubah):
        """Kirim, lalu konfirmasi peringatan yang tampil (seperti pengguna mencentang konfirmasi)."""
        response = self.post_baru(**ubah)
        form = response.context["form"]
        self.assertTrue(form.peringatan, "seharusnya ada peringatan yang perlu dikonfirmasi")
        return form.peringatan, self.post_baru(
            konfirmasi_peringatan="1", kode_peringatan=form.kode_peringatan_baru, **ubah
        )

    def kredensial_baru(self, **filter_):
        return Kredensial.objects.get(dasar_formulir="FASKES_BARU", **filter_)


@override_settings(**PRODUCTION)
class AlurAFaskesMasterTests(FaskesBaruBase):
    """Skenario 1-4: routing otomatis existing tidak berubah walau fitur faskes baru hidup."""

    def post_master(self, faskes, **tambahan):
        data = dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=faskes.pk, periode=2027)
        return self.client.post(self.url(), {**data, **tambahan})

    def test_master_rs_klinik_puskesmas_dan_nama_tetap_dirutekan_otomatis(self):
        harapan = [
            (self.rs, "RS", "TERVERIFIKASI", "kredensial:identitas"),
            (self.klinik, "PRATAMA", "TERVERIFIKASI", "pratama:formulir"),
            (self.puskesmas, "PRATAMA", "TERVERIFIKASI", "pratama:formulir"),
            (self.nama_rs, "RS", "NAMA", "kredensial:identitas"),
            (self.nama_klinik, "PRATAMA", "NAMA", "pratama:formulir"),
        ]
        for faskes, formulir, dasar, tujuan in harapan:
            with self.subTest(faskes=faskes.nama_faskes):
                response = self.post_master(faskes)
                k = Kredensial.objects.get(faskes=faskes)
                self.assertRedirects(response, reverse(tujuan, args=[k.pk]), fetch_redirect_response=False)
                self.assertEqual((k.jenis_formulir, k.dasar_formulir), (formulir, dasar))
                self.assertEqual(k.kode_faskes_snapshot, faskes.kode_faskes)
        self.assertFalse(Faskes.objects.faskes_baru().exists())

    def test_isian_faskes_baru_dikirim_bersama_faskes_master_diabaikan(self):
        # Manipulasi: memaksa Formulir Pratama untuk RS master, atau Formulir RS untuk klinik master.
        for faskes, formulir in [(self.rs, "RS"), (self.klinik, "PRATAMA")]:
            with self.subTest(faskes=faskes.nama_faskes):
                self.post_master(
                    faskes, nama_faskes_baru="Faskes Palsu", jenis_faskes_baru="XYZ",
                    formulir_faskes_baru="PRATAMA" if formulir == "RS" else "RS",
                    konfirmasi_peringatan="1", kode_peringatan="apa saja",
                )
                self.assertEqual(Kredensial.objects.get(faskes=faskes).jenis_formulir, formulir)
        self.assertFalse(Faskes.objects.faskes_baru().exists())

    def test_halaman_tanpa_pilihan_formulir_manual_untuk_master(self):
        html = self.client.get(self.url()).content.decode()
        self.assertIn('id="faskes-baru" hidden', html)  # isian ALUR B tersembunyi sampai opsi faskes baru dipilih
        with override_settings(FASKES_BARU_AKTIF=False):
            html = self.client.get(self.url()).content.decode()
        self.assertNotIn("formulir_faskes_baru", html)
        self.assertNotIn(faskes_baru.LABEL_PILIHAN, html)
        self.assertNotIn("data-faskes-baru", html)

    def test_api_faskes_tidak_memuat_pilihan_formulir_dan_tidak_memuat_entri_faskes_baru(self):
        self.post_baru(nama_faskes_baru="Klinik Sehat Sentosa")
        self.assertTrue(Faskes.objects.faskes_baru().exists())
        response = self.client.get(reverse("faskes:api_faskes"), {"wilayah": self.w.pk, "kantor": self.kantor.pk})
        hasil = response.json()["results"]
        self.assertEqual({r["kode"] for r in hasil}, {"SIN-0001", "SIN-0002", "SIN-0003", "SIN-0004", "SIN-0005"})
        self.assertFalse(any("formulir_faskes_baru" in r or r["kode"].startswith("BARU-") for r in hasil))

    def test_entri_faskes_baru_tidak_dapat_dipilih_sebagai_faskes_master(self):
        self.post_baru()
        entri = Faskes.objects.faskes_baru().get()
        response = self.post_master(entri, kode_faskes=entri.kode_faskes, periode=2027)
        self.assertIn("faskes", response.context["form"].errors)
        with self.assertRaisesMessage(services.FaskesTidakEligible, "Faskes Baru / Tidak Ada di Daftar"):
            services.buat_kredensial(faskes=entri, periode=2027)
        self.assertEqual(Kredensial.objects.filter(faskes=entri).count(), 1)

    def test_fitur_mati_opsi_faskes_baru_ditolak_seperti_pilihan_tidak_valid(self):
        with override_settings(FASKES_BARU_AKTIF=False):
            response = self.post_baru()
            self.assertIn("faskes", response.context["form"].errors)
            with self.assertRaisesMessage(services.FaskesBaruTidakValid, "tidak aktif"):
                self.buat_baru()
        self.assertFalse(Kredensial.objects.exists())
        self.assertFalse(Faskes.objects.faskes_baru().exists())


@override_settings(**PRODUCTION)
class AlurBFaskesBaruTests(FaskesBaruBase):
    """Skenario 5-10."""

    def test_rs_klinik_puskesmas_dengan_formulir_sesuai_rekomendasi_tanpa_konfirmasi(self):
        kasus = [
            ("RS Harapan Baru", "RUMAH_SAKIT", "RS", "kredensial:identitas"),
            ("Klinik Sehat Sentosa", "KLINIK", "PRATAMA", "pratama:formulir"),
            ("Puskesmas Kelurahan Contoh", "PUSKESMAS", "PRATAMA", "pratama:formulir"),
        ]
        for nama, jenis, formulir, tujuan in kasus:
            with self.subTest(nama=nama):
                response = self.post_baru(nama_faskes_baru=nama, jenis_faskes_baru=jenis, formulir_faskes_baru=formulir)
                k = self.kredensial_baru(nama_faskes_snapshot=nama)
                self.assertRedirects(response, reverse(tujuan, args=[k.pk]), fetch_redirect_response=False)
                self.assertEqual((k.jenis_formulir, k.jenis_faskes_snapshot, k.status), (formulir, jenis, "DRAFT"))
                self.assertRegex(k.kode_faskes_snapshot, r"^BARU-[0-9A-F]{8}$")  # kode sementara, tidak diisi pengguna
                self.assertEqual(k.wilayah_snapshot, self.w.nama)
                entri = k.faskes
                self.assertEqual((entri.sumber, entri.kantor, entri.wilayah), (SumberFaskes.FASKES_BARU, self.kantor, self.w))
                self.assertEqual((entri.jenis_faskes, entri.scope_rumah_sakit), ("BELUM_DIVERIFIKASI", "BELUM_DIVERIFIKASI"))
                if formulir == "RS":
                    self.assertTrue(IdentitasPLKK.objects.filter(kredensial=k).exists())
                    self.assertTrue(AspekLegalitas.objects.filter(kredensial=k).exists())
                    self.assertFalse(FormulirPratama.objects.filter(kredensial=k).exists())
                else:
                    self.assertEqual(k.pratama.jawaban, {})
                    self.assertFalse(IdentitasPLKK.objects.filter(kredensial=k).exists())

    def test_balai_pengobatan_dan_praktik_dokter_bersama_dapat_memilih_kedua_formulir(self):
        for nama, jenis in [("Balai Pengobatan Kasih", "BALAI_PENGOBATAN"), ("Praktik Dokter Bersama Mitra", "PRAKTIK_DOKTER_BERSAMA")]:
            with self.subTest(jenis=jenis, formulir="PRATAMA"):
                self.post_baru(nama_faskes_baru=nama, jenis_faskes_baru=jenis, formulir_faskes_baru="PRATAMA")
                k = self.kredensial_baru(nama_faskes_snapshot=nama, periode=2027)
                self.assertEqual((k.jenis_formulir, k.jenis_faskes_snapshot), ("PRATAMA", jenis))
            with self.subTest(jenis=jenis, formulir="RS"):
                nama_rs = f"{nama} RS"
                peringatan, response = self.post_dengan_konfirmasi(
                    nama_faskes_baru=nama_rs, jenis_faskes_baru=jenis, formulir_faskes_baru="RS", periode=2027
                )
                self.assertIn("Kombinasi tidak lazim", " ".join(peringatan))
                k = self.kredensial_baru(nama_faskes_snapshot=nama_rs, periode=2027)
                self.assertRedirects(response, reverse("kredensial:identitas", args=[k.pk]), fetch_redirect_response=False)
                self.assertEqual((k.jenis_formulir, k.jenis_faskes_snapshot), ("RS", jenis))

    def test_kombinasi_tidak_lazim_wajib_konfirmasi_dua_arah(self):
        kasus = [("RS Harapan Baru", "RUMAH_SAKIT", "PRATAMA"), ("Klinik Sehat Sentosa", "KLINIK", "RS")]
        for nama, jenis, formulir in kasus:
            with self.subTest(jenis=jenis, formulir=formulir):
                response = self.post_baru(nama_faskes_baru=nama, jenis_faskes_baru=jenis, formulir_faskes_baru=formulir)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Kombinasi tidak lazim")
                self.assertContains(response, 'name="konfirmasi_peringatan"')
                self.assertFalse(Kredensial.objects.filter(nama_faskes_snapshot=nama).exists())
                self.assertFalse(Faskes.objects.faskes_baru().filter(nama_faskes=nama).exists())
                kode = response.context["form"].kode_peringatan_baru
                # Centang tanpa penanda / penanda palsu tetap ditolak; penanda yang benar tanpa centang juga ditolak.
                for tambahan in [dict(konfirmasi_peringatan="1"), dict(konfirmasi_peringatan="1", kode_peringatan="palsu"),
                                 dict(kode_peringatan=kode)]:
                    self.post_baru(nama_faskes_baru=nama, jenis_faskes_baru=jenis, formulir_faskes_baru=formulir, **tambahan)
                    self.assertFalse(Kredensial.objects.filter(nama_faskes_snapshot=nama).exists())
                self.post_baru(nama_faskes_baru=nama, jenis_faskes_baru=jenis, formulir_faskes_baru=formulir,
                               konfirmasi_peringatan="1", kode_peringatan=kode)
                k = self.kredensial_baru(nama_faskes_snapshot=nama)
                self.assertEqual((k.jenis_formulir, k.jenis_faskes_snapshot), (formulir, jenis))

    def test_konfirmasi_tidak_berlaku_bila_pilihan_diganti(self):
        response = self.post_baru(jenis_faskes_baru="KLINIK", formulir_faskes_baru="RS")
        kode = response.context["form"].kode_peringatan_baru
        # Konfirmasi untuk Klinik + RS dipakai untuk Puskesmas + RS: peringatan berbeda, wajib konfirmasi ulang.
        response = self.post_baru(jenis_faskes_baru="PUSKESMAS", formulir_faskes_baru="RS", konfirmasi_peringatan="1",
                                  kode_peringatan=kode)
        self.assertContains(response, "Peringatan berubah sejak dikonfirmasi")
        self.assertFalse(Kredensial.objects.exists())

    def test_validasi_input_kosong_panjang_dan_pilihan_tidak_valid(self):
        kasus = [
            (dict(nama_faskes_baru=""), "nama_faskes_baru", "wajib diisi"),
            (dict(nama_faskes_baru="    \t  "), "nama_faskes_baru", "wajib diisi"),
            (dict(nama_faskes_baru="ab"), "nama_faskes_baru", "minimal 3"),
            (dict(nama_faskes_baru="K" * (faskes_baru.NAMA_MAKS + 1)), "nama_faskes_baru", "maksimal 150"),
            (dict(nama_faskes_baru="12345"), "nama_faskes_baru", "harus mengandung huruf"),
            (dict(nama_faskes_baru="Klinik​Sehat"), "nama_faskes_baru", "tidak diizinkan"),
            (dict(jenis_faskes_baru=""), "jenis_faskes_baru", "Pilih jenis faskes"),
            (dict(jenis_faskes_baru="LAINNYA"), "jenis_faskes_baru", "tidak valid"),
            (dict(jenis_faskes_baru="BELUM_DIVERIFIKASI"), "jenis_faskes_baru", "tidak valid"),
            (dict(formulir_faskes_baru=""), "formulir_faskes_baru", "Pilih jenis formulir"),
            (dict(formulir_faskes_baru="PRATAMA_PLUS"), "formulir_faskes_baru", "tidak valid"),
            (dict(kantor=self.kantor_wilayah_lain.pk), "kantor", "tidak ditemukan"),
            (dict(periode=1999), "periode", ""),
        ]
        for ubah, field, potongan in kasus:
            with self.subTest(ubah=ubah):
                response = self.post_baru(**ubah)
                self.assertEqual(response.status_code, 200)
                errors = response.context["form"].errors
                self.assertIn(field, errors)
                self.assertIn(potongan, " ".join(errors[field]))
        self.assertFalse(Kredensial.objects.exists())
        self.assertFalse(Faskes.objects.faskes_baru().exists())

    def test_nama_dirapikan_dan_kode_dari_browser_diabaikan(self):
        self.post_baru(nama_faskes_baru="   Klinik   Sehat \t Sentosa  ", kode_faskes="KODE-RESMI-PALSU")
        k = self.kredensial_baru()
        self.assertEqual(k.nama_faskes_snapshot, "Klinik Sehat Sentosa")
        self.assertTrue(k.kode_faskes_snapshot.startswith("BARU-"))
        self.assertFalse(Faskes.objects.filter(kode_faskes="KODE-RESMI-PALSU").exists())

    def test_pratama_belum_tersedia_ditolak_di_form_dan_service(self):
        for nomor, flag in enumerate(["FORMULIR_PRATAMA_AKTIF", "KLASIFIKASI_FASKES_AKTIF"]):
            with self.subTest(flag=flag), override_settings(**{flag: False}):
                response = self.post_baru()
                self.assertIn("belum tersedia", " ".join(response.context["form"].errors["formulir_faskes_baru"]))
                self.assertContains(self.client.get(self.url()), "(belum tersedia)")
                with self.assertRaisesMessage(services.FaskesBaruTidakValid, "belum tersedia"):
                    self.buat_baru(nama="Klinik Sehat")
                # Formulir RS tetap dapat dipilih (dengan konfirmasi kombinasi).
                _, response = self.post_dengan_konfirmasi(formulir_faskes_baru="RS", nama_faskes_baru=f"RS Baru {nomor}")
                self.assertEqual(response.status_code, 302)
        self.assertFalse(Kredensial.objects.filter(jenis_formulir="PRATAMA").exists())

    def test_service_memvalidasi_ulang_tanpa_form(self):
        kasus = [
            (dict(nama=" "), "wajib diisi"),
            (dict(jenis="LAINNYA"), "tidak valid"),
            (dict(formulir="X"), "tidak valid"),
        ]
        dasar = dict(kantor=self.kantor, nama="Klinik Sehat", jenis="KLINIK", formulir="PRATAMA", periode=2026)
        for ubah, pesan in kasus:
            with self.subTest(ubah=ubah), self.assertRaisesMessage(services.FaskesBaruTidakValid, pesan):
                services.buat_kredensial_faskes_baru(**{**dasar, **ubah})
        self.assertFalse(Faskes.objects.faskes_baru().exists())

    def test_faskes_baru_dan_periode_sama_menjadi_pengajuan_baru_pada_entri_sama(self):
        self.post_baru(nama_faskes_baru="Klinik Sehat Sentosa")
        pertama = self.kredensial_baru()
        response = self.post_baru(nama_faskes_baru="KLINIK SEHAT  SENTOSA")  # beda huruf/spasi = faskes baru yang sama
        self.assertEqual(response.status_code, 302)  # tidak ditolak: pengajuan baru
        kedua = Kredensial.objects.exclude(pk=pertama.pk).get()
        self.assertEqual((kedua.faskes_id, kedua.periode, kedua.versi), (pertama.faskes_id, 2027, 2))
        self.assertEqual(kedua.kode_faskes_snapshot, pertama.kode_faskes_snapshot)
        ketiga = self.buat_baru(nama="klinik sehat sentosa")
        self.assertEqual((ketiga.faskes_id, ketiga.versi), (pertama.faskes_id, 3))
        rejected = self.post_baru(nama_faskes_baru="Klinik Sehat Sentosa", periode=2028)
        self.assertContains(rejected, "Periode kredensial baru harus 2027.")
        self.assertEqual(Kredensial.objects.count(), 3)
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)
        # Kantor cabang lain = entri lain dengan kode sementara lain (dengan peringatan kemungkinan duplikat).
        peringatan, _ = self.post_dengan_konfirmasi(kantor=self.kantor_lain.pk, nama_faskes_baru="Klinik Sehat Sentosa")
        self.assertIn(pertama.kode_faskes_snapshot, " ".join(peringatan))
        self.assertEqual(Faskes.objects.faskes_baru().count(), 2)

    def test_nama_mirip_master_diberi_peringatan_kemungkinan_duplikat(self):
        kasus = ["RS Sintetis Alfa", "Rumah Sakit Sintetis Alfa", "RS SINTETIS ALPA", "Klinik Pratama Sintetis Beta"]
        for nama in kasus:
            with self.subTest(nama=nama):
                jenis, formulir = ("KLINIK", "PRATAMA") if "Klinik" in nama else ("RUMAH_SAKIT", "RS")
                peringatan, response = self.post_dengan_konfirmasi(
                    nama_faskes_baru=nama, jenis_faskes_baru=jenis, formulir_faskes_baru=formulir, periode=2027
                )
                teks = " ".join(peringatan)
                self.assertIn("Kemungkinan duplikat", teks)
                self.assertIn("SIN-000", teks)
                self.assertEqual(response.status_code, 302)

    def test_nama_berbeda_tanpa_peringatan(self):
        response = self.post_baru(nama_faskes_baru="Klinik Sehat Sentosa")
        self.assertEqual(response.status_code, 302)

    def test_peringatan_ditampilkan_di_halaman_dengan_isian_tetap(self):
        response = self.post_baru(nama_faskes_baru="RS Sintetis Alfa", jenis_faskes_baru="RUMAH_SAKIT", formulir_faskes_baru="RS")
        html = response.content.decode()
        self.assertIn('id="peringatan-faskes-baru"', html)
        self.assertNotIn('id="faskes-baru" hidden', html)
        self.assertIn('value="RS Sintetis Alfa"', html)
        self.assertRegex(html, r'<option value="baru" selected>')

    def test_kunci_dan_pengiriman_bersamaan_memakai_entri_yang_sudah_dibuat(self):
        # Simulasi pengiriman lain yang membuat entri lebih dulu: insert bentrok (IntegrityError) -> entri itu dipakai.
        lain = Faskes.objects.create(
            wilayah=self.w, kantor=self.kantor, kode_faskes="BARU-AAAA0001", nama_faskes="Klinik Bersamaan",
            sumber=SumberFaskes.FASKES_BARU,
        )
        with mock.patch("apps.kredensial.services._entri_faskes_baru", side_effect=[None, lain]):
            k = self.buat_baru(nama="klinik bersamaan")
        self.assertEqual(k.faskes_id, lain.pk)
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)

    def test_kode_sementara_bentrok_dicoba_ulang(self):
        Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="BARU-00000001", nama_faskes="Lain",
                              sumber=SumberFaskes.FASKES_BARU)
        with mock.patch("apps.faskes.faskes_baru.kode_sementara", side_effect=["BARU-00000001", "BARU-00000002"]):
            k = self.buat_baru(nama="Klinik Sehat")
        self.assertEqual(k.kode_faskes_snapshot, "BARU-00000002")

    def test_hapus_draft_faskes_baru_ikut_menghapus_entri_yang_tidak_dipakai(self):
        k1 = self.buat_baru(nama="RS Harapan Baru", jenis="RUMAH_SAKIT", formulir="RS", periode=2026)
        k2 = self.buat_baru(nama="RS Harapan Baru", jenis="RUMAH_SAKIT", formulir="RS", periode=2027)
        jumlah_master = Faskes.objects.master().count()
        services.hapus_kredensial(k1.pk)
        self.assertTrue(Faskes.objects.filter(pk=k2.faskes_id).exists())  # masih dipakai periode 2027
        services.hapus_kredensial(k2.pk)
        self.assertFalse(Faskes.objects.faskes_baru().exists())
        self.assertEqual(Faskes.objects.master().count(), jumlah_master)

    def test_dashboard_dan_halaman_rs_menampilkan_penanda(self):
        self.post_baru(nama_faskes_baru="RS Harapan Baru", jenis_faskes_baru="RUMAH_SAKIT", formulir_faskes_baru="RS")
        k = self.kredensial_baru()
        self.assertContains(self.client.get(reverse("kredensial:dashboard")), "Faskes Baru / Belum Diverifikasi")
        response = self.client.get(reverse("kredensial:detail", args=[k.pk]))
        self.assertContains(response, "Faskes Baru / Belum Diverifikasi")
        self.assertContains(response, k.kode_faskes_snapshot)
        self.assertContains(response, "(kode sementara, bukan kode resmi)")
        self.assertNotContains(response, "diisi pengguna, belum diverifikasi")
        self.assertContains(response, "Nama, jenis faskes, dan formulir diisi pengguna")
        self.assertContains(response, "dipilih pengguna, belum diverifikasi")


@override_settings(**PRODUCTION)
class AlurBEndToEndTests(FaskesBaruBase):
    """Skenario 11: buat draft -> isi -> simpan -> buka kembali -> hasil -> PDF; formulir tetap sama setelah dibuka ulang."""

    def setUp(self):
        super().setUp()
        dokumen_lengkap(self)  # legalitas Ya tanpa upload; aturan dokumen Pratama diuji di apps/pratama/tests/test_dokumen.py

    def payload_pratama(self, **kwargs):
        data = {i["kode"]: "Sintetis" for i in katalog.IDENTITAS}
        data.update(email="klinik@example.test", email_pemilik="pemilik@example.test", kode_pos="00123",
                    nomor_telepon="081200000001", telepon_dokter="081200000002", telepon_pemilik="081200000003",
                    npwp="01.234.567.8-901.000", status_kepemilikan="Swasta", revisi="0", aksi="selesai", **jawaban_max())
        data.update(kwargs)
        return data

    def test_pratama_klinik_sampai_pdf(self):
        self.post_baru(nama_faskes_baru="Klinik Sehat Sentosa")
        k = self.kredensial_baru()
        url = reverse("pratama:formulir", args=[k.pk])
        self.assertContains(self.client.get(url), "Faskes Baru / Belum Diverifikasi")
        self.assertRedirects(self.client.post(url, self.payload_pratama(aksi="draft", revisi="0")), reverse("pratama:hasil", args=[k.pk]))
        response = self.client.get(url)  # dibuka kembali: isian tersimpan, jenis + nama dari draft
        self.assertEqual(response.context["form"]["email"].value(), "klinik@example.test")
        self.assertEqual(response.context["form"]["jenis"].value(), "KLINIK")
        self.assertEqual(response.context["form"]["nama"].value(), "Klinik Sehat Sentosa")
        self.client.post(url, self.payload_pratama(revisi="1"))
        hasil = self.client.get(reverse("pratama:hasil", args=[k.pk]))
        self.assertContains(hasil, "Total 140 / 140")
        self.assertContains(hasil, "Klinik Sehat Sentosa")
        self.assertContains(hasil, "Faskes Baru / Belum Diverifikasi")
        pdf = self.client.get(reverse("pratama:pdf", args=[k.pk]))
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        teks = teks_pdf(pdf.content)
        for unsur in (
            "Klinik Sehat Sentosa",
            "(•) Klinik",
            "Total Nilai Akhir",
            "100,00%",
            "Kategori Kredensial: A",
        ):
            self.assertIn(unsur, teks)
        k.refresh_from_db()
        self.assertEqual((k.jenis_formulir, k.jenis_faskes_snapshot, k.dasar_formulir), ("PRATAMA", "KLINIK", "FASKES_BARU"))
        self.assertRedirects(self.client.get(reverse("kredensial:detail", args=[k.pk])), reverse("pratama:hasil", args=[k.pk]))

    def test_rumah_sakit_dengan_formulir_pratama_sampai_pdf(self):
        self.post_dengan_konfirmasi(nama_faskes_baru="RS Harapan Baru", jenis_faskes_baru="RUMAH_SAKIT",
                                    formulir_faskes_baru="PRATAMA")
        k = self.kredensial_baru()
        url = reverse("pratama:formulir", args=[k.pk])
        response = self.client.get(url)
        self.assertContains(response, "Rumah sakit (faskes baru; tidak ada pada pilihan formulir Pratama)")
        self.assertEqual(response.context["form"]["jenis"].value(), "RUMAH_SAKIT")
        self.client.post(url, self.payload_pratama())
        self.assertContains(self.client.get(reverse("pratama:hasil", args=[k.pk])), "Jenis: Rumah sakit")
        teks = teks_pdf(self.client.get(reverse("pratama:pdf", args=[k.pk])).content)
        self.assertIn("RS Harapan Baru", teks)
        self.assertIn("(•) Rumah sakit", teks)
        self.assertIn("Total Nilai Akhir", teks)
        self.assertIn("Kategori Kredensial: A", teks)
        for label in katalog.JENIS.values():  # Rumah sakit tidak pernah ditandai sebagai salah satu jenis Pratama
            self.assertIn(f"( ) {label}", teks)

    def test_rs_simpan_buka_kembali_dan_formulir_tidak_berubah(self):
        self.post_dengan_konfirmasi(nama_faskes_baru="Klinik Sehat Sentosa", jenis_faskes_baru="KLINIK", formulir_faskes_baru="RS")
        k = self.kredensial_baru()
        url = reverse("kredensial:identitas", args=[k.pk])
        self.assertRedirects(self.client.post(url, {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP}),
                             reverse("kredensial:legalitas", args=[k.pk]), fetch_redirect_response=False)
        response = self.client.get(url)
        self.assertEqual(response.context["form_plkk"]["alamat"].value(), IDENTITAS_LENGKAP["plkk-alamat"])
        self.assertContains(response, "Klinik Sehat Sentosa")
        self.assertContains(response, "Faskes Baru / Belum Diverifikasi")
        # Klasifikasi, routing, dan saklar berubah setelah draft dibuat: formulir pilihan tetap RS.
        with override_settings(KLASIFIKASI_FASKES_AKTIF=False, ROUTING_NAMA_FASKES_AKTIF=False, FASKES_BARU_AKTIF=False):
            self.assertEqual(self.client.get(url).status_code, 200)
        k.refresh_from_db()
        self.assertEqual((k.jenis_formulir, k.jenis_faskes_snapshot, k.status), ("RS", "KLINIK", "IN_PROGRESS"))
        self.assertEqual(self.client.get(reverse("pratama:formulir", args=[k.pk])).status_code, 404)


@override_settings(**PRODUCTION)
class IntegritasDataTests(FaskesBaruBase):
    """Skenario 12 + constraint database."""

    def test_master_dan_kredensial_historis_tidak_berubah(self):
        historis = services.buat_kredensial(faskes=self.rs, periode=2025)
        sebelum = digest(Faskes.objects.all()), digest(Kredensial.objects.all()), digest(Wilayah.objects.all()), digest(KantorCabang.objects.all())
        self.post_baru(nama_faskes_baru="Klinik Sehat Sentosa")
        self.post_dengan_konfirmasi(nama_faskes_baru="RS Sintetis Alfa", jenis_faskes_baru="RUMAH_SAKIT", formulir_faskes_baru="RS")
        sesudah = (
            digest(Faskes.objects.master()), digest(Kredensial.objects.filter(pk=historis.pk)),
            digest(Wilayah.objects.all()), digest(KantorCabang.objects.all()),
        )
        self.assertEqual(sesudah, sebelum)
        self.assertEqual(Faskes.objects.faskes_baru().count(), 2)

    def test_constraint_kode_sementara_dan_status_faskes_baru(self):
        kasus = [
            dict(kode_faskes="BARU-12345678", nama_faskes="Master palsu"),  # master tidak boleh berkode sementara
            dict(kode_faskes="baru-12345678", nama_faskes="Master palsu"),
            dict(kode_faskes="BARU-1", nama_faskes="Baru terklasifikasi", sumber=SumberFaskes.FASKES_BARU, jenis_faskes="KLINIK"),
            dict(kode_faskes="BARU-2", nama_faskes="Baru ber-scope", sumber=SumberFaskes.FASKES_BARU,
                 scope_rumah_sakit=ScopeRumahSakit.RUMAH_SAKIT),
            dict(kode_faskes="BARU-3", nama_faskes="Baru tanpa kantor", sumber=SumberFaskes.FASKES_BARU, kantor=None),
            dict(kode_faskes="X-2", nama_faskes="Sumber asing", sumber="LAIN"),
        ]
        for data in kasus:
            with self.subTest(data=data), self.assertRaises(IntegrityError), transaction.atomic():
                Faskes.objects.create(**{"wilayah": self.w, "kantor": self.kantor, **data})
        Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="BARU-4", nama_faskes="Klinik Unik",
                              sumber=SumberFaskes.FASKES_BARU)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="BARU-5", nama_faskes="KLINIK UNIK",
                                  sumber=SumberFaskes.FASKES_BARU)

    def test_constraint_kredensial_faskes_baru(self):
        entri = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="BARU-6", nama_faskes="Klinik X",
                                      sumber=SumberFaskes.FASKES_BARU)
        for data in [dict(jenis_formulir="RS", jenis_faskes_snapshot="LAINNYA"),
                     dict(jenis_formulir="PRATAMA", jenis_faskes_snapshot="BELUM_DIVERIFIKASI"),
                     dict(jenis_formulir="RS", jenis_faskes_snapshot="")]:
            with self.subTest(data=data), self.assertRaises(IntegrityError), transaction.atomic():
                Kredensial.objects.create(faskes=entri, periode=2026, dasar_formulir="FASKES_BARU", **data)
        # Rumah Sakit + Pratama hanya sah untuk faskes baru (bukan dasar lain).
        with self.assertRaises(IntegrityError), transaction.atomic():
            Kredensial.objects.create(faskes=self.rs, periode=2026, jenis_formulir="PRATAMA",
                                      jenis_faskes_snapshot="RUMAH_SAKIT", dasar_formulir="TERVERIFIKASI")
        Kredensial.objects.create(faskes=entri, periode=2026, jenis_formulir="PRATAMA", jenis_faskes_snapshot="RUMAH_SAKIT",
                                  dasar_formulir="FASKES_BARU")

    def test_klasifikasi_tidak_dapat_memverifikasi_faskes_baru(self):
        self.post_baru()
        entri = Faskes.objects.faskes_baru().get()
        with override_settings(AUTH_WAJIB=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True):
            from django.contrib.auth.models import Permission
            from django.contrib.auth import get_user_model

            petugas = get_user_model().objects.create_user("petugas@example.test", email="petugas@example.test")
            petugas.user_permissions.add(Permission.objects.get(codename="klasifikasi_jenis_faskes"))
            self.client.force_login(petugas)
            self.assertEqual(self.client.get(reverse("faskes:klasifikasi", args=[entri.pk])).status_code, 404)
            self.assertEqual(self.client.post(reverse("faskes:klasifikasi", args=[entri.pk]), {"jenis": "KLINIK"}).status_code, 404)
            daftar = self.client.get(reverse("faskes:daftar_klasifikasi"), {"jenis": "SEMUA"})
            self.assertNotContains(daftar, entri.kode_faskes)
        entri.refresh_from_db()
        self.assertEqual(entri.jenis_faskes, "BELUM_DIVERIFIKASI")
        # Jalur langsung pun gagal tertutup di database.
        with self.assertRaises(IntegrityError), transaction.atomic():
            Faskes.objects.filter(pk=entri.pk).update(jenis_faskes="KLINIK", scope_rumah_sakit="NON_RUMAH_SAKIT")


def teks_pdf(isi):
    import pypdfium2 as pdfium

    dokumen = pdfium.PdfDocument(isi)
    try:
        # Spasi/baris baru dinormalkan: teks sel tabel dipotong per baris oleh PDF.
        return " ".join(" ".join(halaman.get_textpage().get_text_range() for halaman in dokumen).split())
    finally:
        dokumen.close()


@override_settings(**PRODUCTION)
class PemilihFaskesUiTests(FaskesBaruBase):
    """Halaman Buat Draft: satu pemilih faskes (cari + pilih), tombol faskes baru, panel 3a-3c, tanpa kode untuk faskes baru.

    Perilaku interaktif (mengetik, memilih, membuka/menutup panel, lebar layar HP) dijalankan oleh kredensial_baru.js dan
    diuji di browser; di sini struktur halaman yang dirender server dan keadaan setelah halaman dikirim ulang.
    """

    def html(self, response=None):
        return (response or self.client.get(self.url())).content.decode()

    def test_satu_pemilih_faskes_tanpa_kolom_cari_terpisah(self):
        html = self.html()
        self.assertEqual(html.count('role="combobox"'), 1)
        self.assertIn('id="pilih-faskes"', html)
        self.assertIn('aria-controls="daftar-faskes"', html)
        self.assertIn('id="daftar-faskes" role="listbox"', html)
        self.assertIn('placeholder="Cari nama atau kode faskes..."', html)
        self.assertNotIn('id="cari-faskes"', html)
        self.assertNotIn('type="search"', html)
        self.assertEqual(html.count('name="faskes"'), 1)  # nilai yang dikirim tetap satu field faskes

    def test_tombol_faskes_baru_ada_dan_panel_3a_3c_tersembunyi_secara_default(self):
        html = self.html()
        self.assertRegex(html, r'<button type="button"[^>]*id="tombol-faskes-baru"[^>]*aria-expanded="false">'
                               r"\+ Faskes Baru / Tidak Ada di Daftar</button>")
        self.assertIn('id="faskes-baru" hidden', html)
        self.assertIn('id="batal-faskes-baru"', html)
        for label in ("3a. Nama Faskes Baru", "3b. Jenis Faskes", "3c. Jenis Formulir Kredensial"):
            self.assertIn(label, html)
        self.assertIn('<div class="field" id="field-kode">', html)  # faskes master: kode otomatis tampil
        self.assertIn('<span id="nomor-periode">5</span>', html)
        self.assertNotIn("Ketik kode faskes", html)

    def test_panel_faskes_baru_tanpa_kotak_info_label_dan_batal_tetap(self):
        html = self.html()
        panel = re.search(r'<div class="faskes-baru" id="faskes-baru".*?json_script|<div class="faskes-baru" id="faskes-baru".*?</script>',
                          html, re.S).group(0)
        self.assertNotIn('class="note"', panel)
        self.assertNotIn("Faskes ini tidak ada di daftar master", panel)
        self.assertIn('<span class="badge badge--faskes-baru">Faskes Baru / Belum Diverifikasi</span>', panel)
        self.assertIn('id="batal-faskes-baru"', panel)
        for label in ("3a. Nama Faskes Baru", "3b. Jenis Faskes", "3c. Jenis Formulir Kredensial"):
            self.assertIn(label, panel)

    def test_fitur_mati_tanpa_tombol_dan_panel_faskes_baru(self):
        with override_settings(FASKES_BARU_AKTIF=False):
            html = self.html()
        self.assertNotIn('id="tombol-faskes-baru"', html)
        self.assertNotIn('id="faskes-baru"', html)
        self.assertIn('id="pilih-faskes"', html)

    def test_mode_faskes_baru_setelah_galat_panel_terbuka_tanpa_kolom_kode(self):
        html = self.html(self.post_baru(jenis_faskes_baru=""))
        self.assertNotIn('id="faskes-baru" hidden', html)
        self.assertRegex(html, r'id="tombol-faskes-baru"[^>]*aria-expanded="true" hidden>')
        self.assertIn('<div class="field" id="field-kode" hidden>', html)
        self.assertRegex(html, r'<input type="text" id="kode-faskes" name="kode_faskes"[^>]*disabled>')
        self.assertIn('<span id="nomor-periode">4</span>', html)
        self.assertRegex(html, r'<option value="baru" selected>')
        self.assertNotIn("Kode faskes wajib", html)

    def test_mode_master_setelah_galat_faskes_tetap_terpilih_dan_kode_tampil(self):
        response = self.client.post(self.url(), dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=self.rs.pk, periode=1999))
        self.assertIn("periode", response.context["form"].errors)
        html = self.html(response)
        self.assertRegex(html, rf'<option value="{self.rs.pk}"[^>]*\bselected\b[^>]*>')
        self.assertIn('id="faskes-baru" hidden', html)
        self.assertIn('<div class="field" id="field-kode">', html)
        self.assertNotRegex(html, r'id="kode-faskes"[^>]*disabled')

    def test_opsi_master_membawa_formulir_otomatis_tanpa_label_verifikasi_di_teks(self):
        # Halaman dikirim ulang (galat periode): opsi master dirender server dengan formulir hasil routing.
        response = self.client.post(self.url(), dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=self.nama_rs.pk, periode=1999))
        html = re.search(r'<select name="faskes".*?</select>', self.html(response), re.S).group(0)
        harapan = {self.rs: "RS", self.klinik: "PRATAMA", self.puskesmas: "PRATAMA", self.nama_rs: "RS", self.nama_klinik: "PRATAMA"}
        for faskes, formulir in harapan.items():
            with self.subTest(faskes=faskes.nama_faskes):
                opsi = re.search(rf'<option value="{faskes.pk}"[^>]*>([^<]*)</option>', html)
                self.assertIn(f'data-formulir="{formulir}"', opsi.group(0))
                self.assertIn('data-bisa-dibuat="1"', opsi.group(0))
                self.assertEqual(opsi.group(1).strip(), faskes.nama_faskes)  # teks opsi = nama saja
        self.assertIn('data-terverifikasi="0"', html)  # status asli tetap dibawa (tidak dianggap terverifikasi)
        self.assertNotIn("— Belum diverifikasi", html)
        self.assertIn("Faskes Baru / Belum Diverifikasi", self.html(response))  # penanda faskes baru tetap

    def test_menampilkan_halaman_dan_membuat_draft_tidak_mengubah_status_verifikasi(self):
        sebelum = list(Faskes.objects.master().order_by("pk").values_list("pk", "jenis_faskes", "scope_rumah_sakit"))
        self.client.get(self.url())
        self.client.post(self.url(), dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=self.nama_rs.pk, periode=2027))
        self.client.post(self.url(), dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=self.nama_klinik.pk, periode=2027))
        self.assertEqual(list(Faskes.objects.master().order_by("pk").values_list("pk", "jenis_faskes", "scope_rumah_sakit")), sebelum)
        self.assertEqual(Kredensial.objects.get(faskes=self.nama_rs).jenis_formulir, "RS")
        self.assertEqual(Kredensial.objects.get(faskes=self.nama_klinik).jenis_formulir, "PRATAMA")
        self.assertEqual(Faskes.objects.get(pk=self.nama_rs.pk).jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    def test_skrip_menampilkan_jenis_formulir_otomatis_bukan_label_verifikasi(self):
        from django.contrib.staticfiles import finders

        with open(finders.find("js/kredensial_baru.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertNotIn("jenisLabel", js)
        self.assertNotIn('"Jenis faskes: "', js)
        self.assertIn('"Jenis formulir: "', js)
        self.assertIn('" (ditentukan otomatis)"', js)
        self.assertIn('{ RS: "Rumah Sakit", PRATAMA: "Pratama" }', js)

    def test_skrip_tidak_lagi_memakai_kolom_cari_dan_kode_manual(self):
        from django.contrib.staticfiles import finders

        with open(finders.find("js/kredensial_baru.js"), encoding="utf-8") as f:
            js = f.read()
        for lama in ("cari-faskes", "kode-wajib", "bantuan-kode", "pesanKodeBaru", "Ketik kode faskes"):
            self.assertNotIn(lama, js)
        for baru in ('"pilih-faskes"', '"tombol-faskes-baru"', '"batal-faskes-baru"', "kodeInput.disabled = alurBaru"):
            self.assertIn(baru, js)


@override_settings(**PRODUCTION)
class KodeFaskesBaruTests(FaskesBaruBase):
    """Faskes baru tidak punya isian kode (kode sementara dari sistem); faskes master tetap kode otomatis readonly."""

    def errors(self, response):
        return " ".join(response.context["form"].errors.get("kode_faskes", []))

    def test_master_tetap_kode_otomatis_readonly(self):
        html = self.client.get(self.url()).content.decode()
        self.assertRegex(html, r'id="kode-faskes" name="kode_faskes" class="field__readonly" readonly placeholder="Otomatis"')
        data = dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=self.rs.pk, periode=2027)
        response = self.client.post(self.url(), {**data, "kode_faskes": "KODE-LAIN-1"})
        self.assertIn("tidak sesuai", self.errors(response))
        self.client.post(self.url(), {**data, "kode_faskes": self.rs.kode_faskes})
        self.assertEqual(Kredensial.objects.get(faskes=self.rs).kode_faskes_snapshot, "SIN-0001")
        self.assertFalse(Faskes.objects.faskes_baru().exists())

    def test_kode_tidak_diminta_dan_nilai_kiriman_diabaikan(self):
        # Tanpa kode, kode resmi orang lain, terlalu panjang, berspasi, berawalan cadangan: semua diabaikan, tidak divalidasi.
        kasus = [(None, "Klinik Anggrek"), ("", "Klinik Bougenville"), ("SIN-0001", "Klinik Cempaka"),
                 ("K" * 40, "Klinik Dahlia"), ("AB 12", "Klinik Edelweis"), ("BARU-1234", "Klinik Flamboyan")]
        for kode, nama in kasus:
            with self.subTest(kode=kode):
                data = self.data_baru(nama_faskes_baru=nama)
                if kode is not None:
                    data["kode_faskes"] = kode
                response = self.client.post(self.url(), data)
                self.assertEqual(response.status_code, 302)
                k = self.kredensial_baru(nama_faskes_snapshot=nama)
                self.assertRegex(k.kode_faskes_snapshot, r"^BARU-[0-9A-F]{8}$")
                self.assertTrue(k.kode_sementara)
        self.assertEqual(len(set(Faskes.objects.faskes_baru().values_list("kode_faskes", flat=True))), len(kasus))
        self.assertEqual(Faskes.objects.filter(kode_faskes__iexact="SIN-0001").count(), 1)

    def test_pesan_sukses_menyebut_kode_sementara(self):
        response = self.client.post(self.url(), self.data_baru(), follow=True)
        k = self.kredensial_baru()
        pesan = " ".join(str(m) for m in response.context["messages"])
        self.assertIn(f"kode {k.kode_faskes_snapshot} adalah kode sementara, bukan kode faskes resmi", pesan)

    def test_entri_lama_berkode_isian_pengguna_dipakai_ulang_tanpa_isian_kode(self):
        # Entri dari versi sebelumnya (kode diketik pengguna) tetap sah: periode lain memakai entri dan kode yang sama.
        lama = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="000123",
                                     nama_faskes="Klinik Harapan Kasih", sumber=SumberFaskes.FASKES_BARU)
        response = self.client.post(self.url(), self.data_baru(nama_faskes_baru="klinik harapan kasih"), follow=True)
        k = self.kredensial_baru()
        self.assertEqual((k.faskes_id, k.kode_faskes_snapshot, k.kode_sementara), (lama.pk, "000123", False))
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)
        self.assertContains(response, "000123 (kode diisi pengguna)")
        self.assertIn("kode 000123 tercatat untuk faskes baru ini", " ".join(str(m) for m in response.context["messages"]))
        detail = self.client.get(reverse("pratama:hasil", args=[k.pk]))
        self.assertContains(detail, "000123 (kode diisi pengguna)")
        lama.refresh_from_db()
        self.assertEqual(lama.kode_faskes, "000123")

    def test_entri_lama_berkode_sementara_dipakai_ulang(self):
        lama = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="BARU-1A2B3C4D",
                                     nama_faskes="Klinik Kenanga Lestari", sumber=SumberFaskes.FASKES_BARU)
        self.buat_baru(nama="Klinik Kenanga Lestari", formulir="RS", periode=2026)
        self.assertEqual(self.post_baru(nama_faskes_baru="KLINIK KENANGA LESTARI", periode=2027).status_code, 302)
        self.assertEqual(
            set(Kredensial.objects.values_list("faskes_id", "kode_faskes_snapshot")), {(lama.pk, "BARU-1A2B3C4D")}
        )
        self.assertContains(
            self.client.get(reverse("kredensial:detail", args=[self.kredensial_baru(periode=2026).pk])),
            "kode sementara, bukan kode resmi",
        )
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)

    def test_routing_otomatis_master_tetap_dan_data_historis_utuh(self):
        historis = services.buat_kredensial(faskes=self.rs, periode=2025)
        sebelum = digest(Faskes.objects.all()), digest(Kredensial.objects.all())
        self.post_baru(nama_faskes_baru="Klinik Harapan Kasih", kode_faskes="SIN-0002")  # kode kiriman diabaikan
        self.assertEqual((digest(Faskes.objects.master()), digest(Kredensial.objects.filter(pk=historis.pk))), sebelum)
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)
        for faskes, formulir in [(self.rs, "RS"), (self.klinik, "PRATAMA"), (self.nama_klinik, "PRATAMA")]:
            with self.subTest(faskes=faskes.nama_faskes):
                self.client.post(self.url(), dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=faskes.pk, periode=2027))
                self.assertEqual(Kredensial.objects.get(faskes=faskes, periode=2027).jenis_formulir, formulir)
