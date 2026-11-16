"""Routing formulir dari NAMA faskes (ROUTING_NAMA_FASKES_AKTIF): deteksi penanda, keputusan routing, integrasi lewat form
"Buat Draft Kredensial" yang sudah ada, penegakan di backend, dan pelestarian master/histori. Semua data fiktif.

Aturan yang diuji: klasifikasi terverifikasi selalu didahulukan; jenis BELUM_DIVERIFIKASI -> RS/RSUD/Rumah Sakit = RS,
Klinik (termasuk Utama) / Puskesmas / Pusat Kesehatan Masyarakat / Balai Pengobatan / Praktik Dokter Bersama = Pratama,
tanpa penanda = RS (default routing, bukan klasifikasi resmi),
penanda bertentangan = ditolak untuk ditinjau. `Faskes.jenis_faskes` tidak pernah ditulis oleh routing nama.
"""

from io import StringIO

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from apps.faskes import klasifikasi, routing_nama
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, LogKlasifikasiFaskes, ScopeRumahSakit, Wilayah
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import Kredensial
from apps.pratama import services as pratama_services

from .test_klasifikasi import BuatKredensialBase, petugas

RS, KLINIK, PUSKESMAS = routing_nama.PENANDA_RS, routing_nama.PENANDA_KLINIK, routing_nama.PENANDA_PUSKESMAS
BALAI = routing_nama.PENANDA_BALAI_PENGOBATAN
PRAKTIK = routing_nama.PENANDA_PRAKTIK_DOKTER_BERSAMA
ROUTING_NAMA = override_settings(KLASIFIKASI_FASKES_AKTIF=True, ROUTING_NAMA_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True)
SEMUA_FLAG_MATI = override_settings(KLASIFIKASI_FASKES_AKTIF=False, ROUTING_NAMA_FASKES_AKTIF=False, FORMULIR_PRATAMA_AKTIF=False)


class DeteksiPenandaTests(SimpleTestCase):
    def test_penanda_rs(self):
        for nama in ("RS HARAPAN", "RSUD KOTA UJI", "Rumah Sakit Umum Uji", "RUMAH SAKIT", "rs. uji", "RS-UJI", "UJI (RS)",
                     "Rumah   Sakit\tUji", "RSUD."):
            with self.subTest(nama=nama):
                self.assertEqual(routing_nama.deteksi_penanda(nama), {RS})

    def test_penanda_klinik(self):
        for nama in ("KLINIK UJI", "Klinik Pratama Sehat", "Klinik Utama Sehat", "UJI KLINIK", "klinik-uji", "KLINIK"):
            with self.subTest(nama=nama):
                self.assertEqual(routing_nama.deteksi_penanda(nama), {KLINIK})

    def test_penanda_puskesmas(self):
        for nama in ("PUSKESMAS KECAMATAN UJI", "Puskesmas", "Pusat Kesehatan Masyarakat Uji", "UJI PUSAT  KESEHATAN MASYARAKAT"):
            with self.subTest(nama=nama):
                self.assertEqual(routing_nama.deteksi_penanda(nama), {PUSKESMAS})

    def test_penanda_balai_pengobatan_dan_praktik_dokter_bersama(self):
        kasus = (
            ("Balai Pengobatan Uji", BALAI), ("UJI balai-pengobatan", BALAI),
            ("BALAI   PENGOBATAN", BALAI), ("Praktik Dokter Bersama Uji", PRAKTIK),
            ("UJI praktik.dokter.bersama", PRAKTIK), ("PRAKTIK  DOKTER   BERSAMA", PRAKTIK),
        )
        for nama, penanda in kasus:
            with self.subTest(nama=nama):
                self.assertEqual(routing_nama.deteksi_penanda(nama), {penanda})

    def test_tanpa_penanda_dan_tidak_false_positive_di_tengah_kata(self):
        for nama in ("", None, "UJI SEHAT", "PRS UJI", "HARSA", "ARSIP", "RSA UJI", "BRSUD", "RSUDX", "DRS UJI", "ERSA",
                     "POLIKLINIK UJI", "KLINIKA", "PUSKESMASA", "PUSAT KESEHATAN", "RUMAHSAKIT", "RUMAH SAKITI",
                     "BALAI", "BALAI PENGOBATANX", "XBALAI PENGOBATAN", "BALAIPENGOBATAN",
                     "PRAKTIK DOKTER", "PRAKTIK DOKTER BERSAMAX", "XPRAKTIK DOKTER BERSAMA",
                     "PRAKTIKDOKTERBERSAMA", "RSU UJI", "RSIA UJI", "CORSET"):
            with self.subTest(nama=nama):
                self.assertEqual(routing_nama.deteksi_penanda(nama), frozenset())

    def test_aksen_dan_huruf_besar_kecil(self):
        self.assertEqual(routing_nama.deteksi_penanda("klínik uji"), {KLINIK})
        self.assertEqual(routing_nama.deteksi_penanda("PusKesMas"), {PUSKESMAS})

    def test_penanda_didahului_non_atau_bukan_adalah_negasi_bukan_penanda(self):
        NEGASI = routing_nama.PENANDA_NEGASI
        for nama, harapan in (("FASKES NON RS", {NEGASI}), ("Bukan Rumah Sakit", {NEGASI}), ("NON-KLINIK UJI", {NEGASI}),
                              ("KLINIK NON RS", {KLINIK, NEGASI}), ("BUKAN PUSAT KESEHATAN MASYARAKAT", {NEGASI}),
                              ("NON BALAI PENGOBATAN", {NEGASI}), ("BUKAN PRAKTIK DOKTER BERSAMA", {NEGASI}),
                              ("NONRS", frozenset())):
            with self.subTest(nama=nama):
                self.assertEqual(routing_nama.deteksi_penanda(nama), harapan)

    def test_penanda_ganda_dilaporkan_semuanya(self):
        self.assertEqual(routing_nama.deteksi_penanda("KLINIK RS UJI"), {KLINIK, RS})
        self.assertEqual(routing_nama.deteksi_penanda("PUSKESMAS RUMAH SAKIT"), {PUSKESMAS, RS})
        self.assertEqual(routing_nama.deteksi_penanda("KLINIK PUSKESMAS"), {KLINIK, PUSKESMAS})
        self.assertEqual(routing_nama.deteksi_penanda("RS BALAI PENGOBATAN"), {RS, BALAI})
        self.assertEqual(routing_nama.deteksi_penanda("KLINIK PRAKTIK DOKTER BERSAMA"), {KLINIK, PRAKTIK})
        self.assertEqual(routing_nama.deteksi_penanda("BALAI PENGOBATAN PRAKTIK DOKTER BERSAMA"), {BALAI, PRAKTIK})
        self.assertEqual(routing_nama.deteksi_penanda("RS UJI RSUD"), {RS})  # penanda sama berulang bukan konflik


class RoutingBase(BuatKredensialBase):
    def faskes_nama(self, nama, jenis=JenisFaskes.BELUM_DIVERIFIKASI, scope=ScopeRumahSakit.BELUM_DIVERIFIKASI, kode=None):
        return Faskes.objects.create(
            wilayah=self.wilayah, kantor=self.kantor, kode_faskes=kode or f"N-{Faskes.objects.count():04}",
            nama_faskes=nama, jenis_faskes=jenis, scope_rumah_sakit=scope,
        )

    def keputusan(self, faskes):
        return klasifikasi.tentukan_routing(Faskes.objects.get(pk=faskes.pk))


class TentukanRoutingTests(RoutingBase):
    @ROUTING_NAMA
    def test_belum_diverifikasi_dirutekan_dari_nama(self):
        kasus = {
            "RSUD KOTA UJI": (klasifikasi.FORMULIR_RS, JenisFaskes.BELUM_DIVERIFIKASI, klasifikasi.DASAR_NAMA),
            "Rumah Sakit Umum Uji": (klasifikasi.FORMULIR_RS, JenisFaskes.BELUM_DIVERIFIKASI, klasifikasi.DASAR_NAMA),
            "KLINIK SEHAT": (klasifikasi.FORMULIR_PRATAMA, JenisFaskes.KLINIK, klasifikasi.DASAR_NAMA),
            "Klinik Utama Uji": (klasifikasi.FORMULIR_PRATAMA, JenisFaskes.KLINIK, klasifikasi.DASAR_NAMA),
            "Balai Pengobatan Uji": (klasifikasi.FORMULIR_PRATAMA, JenisFaskes.BALAI_PENGOBATAN, klasifikasi.DASAR_NAMA),
            "Praktik Dokter Bersama Uji": (klasifikasi.FORMULIR_PRATAMA, JenisFaskes.PRAKTIK_DOKTER_BERSAMA, klasifikasi.DASAR_NAMA),
            "PUSKESMAS UJI": (klasifikasi.FORMULIR_PRATAMA, JenisFaskes.PUSKESMAS, klasifikasi.DASAR_NAMA),
            "Pusat Kesehatan Masyarakat Uji": (klasifikasi.FORMULIR_PRATAMA, JenisFaskes.PUSKESMAS, klasifikasi.DASAR_NAMA),
            "UJI SEHAT SENTOSA": (klasifikasi.FORMULIR_RS, JenisFaskes.BELUM_DIVERIFIKASI, klasifikasi.DASAR_DEFAULT_RS),
        }
        for nama, (formulir, snapshot, dasar) in kasus.items():
            with self.subTest(nama=nama):
                r = self.keputusan(self.faskes_nama(nama))
                self.assertIsNone(r.alasan)
                self.assertEqual((r.formulir, r.jenis_snapshot, r.dasar, r.ambigu), (formulir, snapshot, dasar, False))
                self.assertTrue(r.keterangan)  # petugas diberi tahu ini bukan klasifikasi resmi
                self.assertIn("bukan klasifikasi resmi" if dasar == klasifikasi.DASAR_NAMA else "belum diverifikasi", r.keterangan)

    @ROUTING_NAMA
    def test_klasifikasi_terverifikasi_didahulukan_walau_nama_bertentangan(self):
        kasus = [
            ("KLINIK SALAH NAMA", JenisFaskes.RUMAH_SAKIT, klasifikasi.FORMULIR_RS, JenisFaskes.RUMAH_SAKIT),
            ("BALAI PENGOBATAN", JenisFaskes.RUMAH_SAKIT, klasifikasi.FORMULIR_RS, JenisFaskes.RUMAH_SAKIT),
            ("PRAKTIK DOKTER BERSAMA RS", JenisFaskes.RUMAH_SAKIT, klasifikasi.FORMULIR_RS, JenisFaskes.RUMAH_SAKIT),
            ("RS UJI", JenisFaskes.BALAI_PENGOBATAN, klasifikasi.FORMULIR_PRATAMA, JenisFaskes.BALAI_PENGOBATAN),
            ("RS UJI", JenisFaskes.PRAKTIK_DOKTER_BERSAMA, klasifikasi.FORMULIR_PRATAMA, JenisFaskes.PRAKTIK_DOKTER_BERSAMA),
            ("RSUD SALAH NAMA", JenisFaskes.KLINIK, klasifikasi.FORMULIR_PRATAMA, JenisFaskes.KLINIK),
            ("RS KLINIK PUSKESMAS", JenisFaskes.PUSKESMAS, klasifikasi.FORMULIR_PRATAMA, JenisFaskes.PUSKESMAS),
            ("UJI TANPA PENANDA", JenisFaskes.BALAI_PENGOBATAN, klasifikasi.FORMULIR_PRATAMA, JenisFaskes.BALAI_PENGOBATAN),
            ("UJI TANPA PENANDA", JenisFaskes.PRAKTIK_DOKTER_BERSAMA, klasifikasi.FORMULIR_PRATAMA, JenisFaskes.PRAKTIK_DOKTER_BERSAMA),
        ]
        for nama, jenis, formulir, snapshot in kasus:
            with self.subTest(nama=nama, jenis=jenis):
                r = self.keputusan(self.faskes_nama(nama, jenis=jenis))
                self.assertIsNone(r.alasan)
                self.assertEqual((r.formulir, r.jenis_snapshot, r.dasar), (formulir, snapshot, klasifikasi.DASAR_TERVERIFIKASI))

    @ROUTING_NAMA
    def test_lainnya_terverifikasi_tidak_dirutekan_dari_nama(self):
        r = self.keputusan(self.faskes_nama("RS UJI", jenis=JenisFaskes.LAINNYA))
        self.assertIsNone(r.formulir)
        self.assertIn("Belum ada formulir", r.alasan)

    @ROUTING_NAMA
    def test_nama_ambigu_ditolak_tidak_diputuskan_diam_diam(self):
        for nama in ("KLINIK RS UJI", "PUSKESMAS RUMAH SAKIT UJI", "KLINIK PUSKESMAS UJI", "FASKES NON RS", "BUKAN RUMAH SAKIT",
                     "RS BALAI PENGOBATAN UJI", "RSUD PRAKTIK DOKTER BERSAMA UJI",
                     "BALAI PENGOBATAN PRAKTIK DOKTER BERSAMA",
                     "NON BALAI PENGOBATAN UJI", "BUKAN PRAKTIK DOKTER BERSAMA UJI"):
            with self.subTest(nama=nama):
                r = self.keputusan(self.faskes_nama(nama))
                self.assertTrue(r.ambigu)
                self.assertIsNone(r.formulir)
                self.assertIn("bertentangan", r.alasan)
                self.assertIn("Klasifikasi oleh petugas berwenang", r.alasan)

    @ROUTING_NAMA
    def test_cakupan_tercatat_yang_bertentangan_dengan_nama_ditolak(self):
        kasus = [
            ("BALAI PENGOBATAN UJI", ScopeRumahSakit.RUMAH_SAKIT),
            ("PRAKTIK DOKTER BERSAMA UJI", ScopeRumahSakit.RUMAH_SAKIT),
            ("KLINIK UJI", ScopeRumahSakit.RUMAH_SAKIT),  # admin pernah menandai RS, nama berkata klinik
            ("RS UJI", ScopeRumahSakit.NON_RUMAH_SAKIT),  # admin menandai bukan RS, nama berkata RS
        ]
        for nama, scope in kasus:
            with self.subTest(nama=nama, scope=scope):
                r = self.keputusan(self.faskes_nama(nama, scope=scope))
                self.assertTrue(r.ambigu)
                self.assertIsNone(r.formulir)

    @ROUTING_NAMA
    def test_cakupan_bukan_rs_tanpa_penanda_tidak_menjadi_default_rs(self):
        r = self.keputusan(self.faskes_nama("UJI TANPA PENANDA", scope=ScopeRumahSakit.NON_RUMAH_SAKIT))
        self.assertIsNone(r.formulir)
        self.assertFalse(r.ambigu)
        self.assertIn("ditandai bukan rumah sakit", r.alasan)

    @ROUTING_NAMA
    def test_klinik_pada_cakupan_bukan_rs_tetap_pratama(self):
        r = self.keputusan(self.faskes_nama("KLINIK UJI", scope=ScopeRumahSakit.NON_RUMAH_SAKIT))
        self.assertEqual((r.formulir, r.alasan), (klasifikasi.FORMULIR_PRATAMA, None))

    @ROUTING_NAMA
    def test_mode_ketat_belum_diverifikasi_tidak_default_rs(self):
        with override_settings(KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI=False):
            for nama in ("RS UJI", "UJI TANPA PENANDA"):
                with self.subTest(nama=nama):
                    r = self.keputusan(self.faskes_nama(nama))
                    self.assertIsNone(r.formulir)
                    self.assertIn("ditandai bukan rumah sakit", r.alasan)
            self.assertEqual(self.keputusan(self.faskes_nama("KLINIK UJI")).formulir, klasifikasi.FORMULIR_PRATAMA)

    def test_pratama_mati_klinik_ditolak_tidak_pernah_dialihkan_ke_rs(self):
        with override_settings(KLASIFIKASI_FASKES_AKTIF=True, ROUTING_NAMA_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=False):
            for nama in ("KLINIK UJI", "PUSKESMAS UJI", "BALAI PENGOBATAN UJI", "PRAKTIK DOKTER BERSAMA UJI"):
                with self.subTest(nama=nama):
                    r = self.keputusan(self.faskes_nama(nama))
                    self.assertEqual(r.formulir, klasifikasi.FORMULIR_PRATAMA)
                    self.assertIn("belum tersedia", r.alasan)
            self.assertIsNone(self.keputusan(self.faskes_nama("RS UJI")).alasan)  # RS tidak terpengaruh

    def test_saklar_nama_mati_perilaku_pr24_pr25_tidak_berubah(self):
        with override_settings(KLASIFIKASI_FASKES_AKTIF=True, ROUTING_NAMA_FASKES_AKTIF=False, FORMULIR_PRATAMA_AKTIF=True):
            for nama in ("RS UJI", "KLINIK UJI", "UJI TANPA PENANDA"):
                with self.subTest(nama=nama):
                    r = self.keputusan(self.faskes_nama(nama))
                    self.assertIsNone(r.formulir)
                    self.assertIn("belum diverifikasi", r.alasan)

    def test_saklar_nama_tanpa_saklar_routing_diabaikan_alur_lama(self):
        with override_settings(KLASIFIKASI_FASKES_AKTIF=False, ROUTING_NAMA_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True):
            self.assertFalse(klasifikasi.nama_routing_aktif())
            for nama in ("RS UJI", "KLINIK UJI", "UJI TANPA PENANDA"):
                with self.subTest(nama=nama):
                    r = self.keputusan(self.faskes_nama(nama))
                    self.assertEqual((r.formulir, r.dasar, r.alasan), (klasifikasi.FORMULIR_RS, "", None))  # persis alur lama

    def test_default_semua_saklar_mati(self):
        from django.conf import settings

        self.assertFalse(settings.ROUTING_NAMA_FASKES_AKTIF)
        with SEMUA_FLAG_MATI:
            r = self.keputusan(self.faskes_nama("KLINIK UJI"))
            self.assertEqual((r.formulir, r.dasar, r.alasan), (klasifikasi.FORMULIR_RS, "", None))

    @ROUTING_NAMA
    def test_info_jenis_untuk_dropdown_tanpa_mengubah_bentuk_respons(self):
        info = klasifikasi.info_jenis(self.faskes_nama("KLINIK UJI"))
        self.assertEqual(
            set(info), {"jenis", "jenis_label", "terverifikasi", "formulir", "formulir_label", "bisa_dibuat", "keterangan"}
        )
        self.assertEqual((info["jenis"], info["terverifikasi"], info["bisa_dibuat"]), ("BELUM_DIVERIFIKASI", False, True))
        self.assertEqual(info["formulir"], klasifikasi.FORMULIR_PRATAMA)
        self.assertIn("bukan klasifikasi resmi", info["keterangan"])


@ROUTING_NAMA
class BuatDraftDariNamaTests(RoutingBase):
    """Lewat form Buat Draft yang sudah ada (Wilayah -> Kantor -> Faskes -> Kode -> Periode); tanpa halaman baru."""

    def snapshot_master(self):
        return list(Faskes.objects.order_by("pk").values())

    def setUp(self):
        self.rs_nama = self.faskes_nama("RSUD KOTA UJI", kode="N-RS")
        self.klinik = self.faskes_nama("KLINIK SEHAT UJI", kode="N-KLN")
        self.puskesmas = self.faskes_nama("PUSKESMAS UJI", kode="N-PKM")
        self.pkm_panjang = self.faskes_nama("Pusat Kesehatan Masyarakat Contoh", kode="N-PKM2")
        self.polos = self.faskes_nama("SENTOSA SEHAT", kode="N-PLS")
        self.ambigu = self.faskes_nama("KLINIK RS CONTOH", kode="N-AMB")
        self.sebelum = self.snapshot_master()

    def test_rs_default_dan_klinik_puskesmas_membuka_formulir_yang_tepat(self):
        r = self.kirim(self.rs_nama)
        k_rs = Kredensial.objects.get(faskes=self.rs_nama)
        self.assertRedirects(r, reverse("kredensial:identitas", args=[k_rs.pk]))
        self.assertEqual((k_rs.jenis_formulir, k_rs.dasar_formulir, k_rs.jenis_faskes_snapshot), ("RS", "NAMA", "BELUM_DIVERIFIKASI"))

        r = self.kirim(self.polos)
        k_polos = Kredensial.objects.get(faskes=self.polos)
        url_identitas = reverse("kredensial:identitas", args=[k_polos.pk])
        self.assertRedirects(r, url_identitas, fetch_redirect_response=False)
        self.assertEqual((k_polos.jenis_formulir, k_polos.dasar_formulir), ("RS", "DEFAULT_RS"))
        # Pesan sekali-tampil: petugas diberi tahu ini routing bawaan, bukan klasifikasi resmi.
        self.assertContains(self.client.get(url_identitas), "routing bawaan")
        self.assertNotContains(self.client.get(url_identitas), "routing bawaan")

        for faskes, snapshot in ((self.klinik, "KLINIK"), (self.puskesmas, "PUSKESMAS"), (self.pkm_panjang, "PUSKESMAS")):
            with self.subTest(faskes=faskes.kode_faskes):
                r = self.kirim(faskes)
                k = Kredensial.objects.get(faskes=faskes)
                self.assertRedirects(r, reverse("pratama:formulir", args=[k.pk]))
                self.assertEqual((k.jenis_formulir, k.dasar_formulir, k.jenis_faskes_snapshot), ("PRATAMA", "NAMA", snapshot))
                self.assertTrue(k.pratama.pk)

    def test_kategori_tambahan_membuka_pratama_tanpa_mengubah_master_dan_histori(self):
        kasus = [
            (self.faskes_nama("Klinik Utama Uji"), JenisFaskes.KLINIK),
            (self.faskes_nama("Balai Pengobatan Uji"), JenisFaskes.BALAI_PENGOBATAN),
            (self.faskes_nama("Praktik Dokter Bersama Uji"), JenisFaskes.PRAKTIK_DOKTER_BERSAMA),
        ]
        self.kirim(self.rs_nama)
        histori = list(Kredensial.objects.order_by("pk").values())
        master = self.snapshot_master()
        kanwil = list(Wilayah.objects.order_by("pk").values())
        kantor = list(KantorCabang.objects.order_by("pk").values())
        for faskes, snapshot in kasus:
            with self.subTest(nama=faskes.nama_faskes):
                response = self.kirim(faskes)
                k = Kredensial.objects.get(faskes=faskes)
                self.assertRedirects(response, reverse("pratama:formulir", args=[k.pk]))
                self.assertEqual((k.jenis_formulir, k.dasar_formulir, k.jenis_faskes_snapshot), ("PRATAMA", "NAMA", snapshot))
                self.assertTrue(k.pratama.pk)
        self.assertEqual(self.snapshot_master(), master)
        self.assertEqual(list(Wilayah.objects.order_by("pk").values()), kanwil)
        self.assertEqual(list(KantorCabang.objects.order_by("pk").values()), kantor)
        self.assertEqual(list(Kredensial.objects.filter(pk__in=[k["id"] for k in histori]).order_by("pk").values()), histori)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_master_faskes_tidak_berubah_dan_tidak_ada_klasifikasi_resmi(self):
        for faskes in (self.rs_nama, self.klinik, self.puskesmas, self.polos):
            self.kirim(faskes)
        self.assertEqual(Kredensial.objects.count(), 4)
        self.assertEqual(self.snapshot_master(), self.sebelum)  # seluruh kolom semua faskes identik (jenis & scope & updated_at)
        self.assertFalse(Faskes.objects.exclude(jenis_faskes=JenisFaskes.BELUM_DIVERIFIKASI).exists())
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_kasus_ambigu_ditolak_tanpa_draft_dan_pesan_jelas(self):
        response = self.kirim(self.ambigu)
        self.assertEqual(response.status_code, 200)
        self.assertIn("bertentangan", " ".join(response.context["form"].errors["faskes"]))
        self.assertFalse(Kredensial.objects.exists())
        self.assertEqual(self.snapshot_master(), self.sebelum)

    def test_penanda_kategori_tambahan_bertentangan_ditolak_tanpa_draft(self):
        for nama in ("RS Balai Pengobatan Uji", "Rumah Sakit Praktik Dokter Bersama Uji"):
            with self.subTest(nama=nama):
                faskes = self.faskes_nama(nama)
                response = self.kirim(faskes)
                self.assertEqual(response.status_code, 200)
                self.assertIn("bertentangan", " ".join(response.context["form"].errors["faskes"]))
                with self.assertRaises(kredensial_services.FaskesTidakEligible):
                    kredensial_services.buat_kredensial(faskes=faskes, periode=2026)
        self.assertFalse(Kredensial.objects.exists())
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_tamper_post_langsung_tetap_dijaga_service(self):
        with self.assertRaises(kredensial_services.FaskesTidakEligible):
            kredensial_services.buat_kredensial(faskes=self.ambigu, periode=2026)
        # Objek basi (nama lama RS) tidak melewati guard: keputusan dibaca ulang dari database.
        basi = Faskes.objects.get(pk=self.rs_nama.pk)
        Faskes.objects.filter(pk=self.rs_nama.pk).update(nama_faskes="KLINIK RS CAMPURAN")
        with self.assertRaises(kredensial_services.FaskesTidakEligible):
            kredensial_services.buat_kredensial(faskes=basi, periode=2026)
        self.assertFalse(Kredensial.objects.exists())

    def test_klasifikasi_terverifikasi_menang_pada_form_yang_sama(self):
        Faskes.objects.filter(pk=self.klinik.pk).update(jenis_faskes=JenisFaskes.RUMAH_SAKIT)  # nama klinik, resmi RS
        Faskes.objects.filter(pk=self.rs_nama.pk).update(jenis_faskes=JenisFaskes.PUSKESMAS)  # nama RSUD, resmi puskesmas
        self.kirim(self.klinik)
        self.kirim(self.rs_nama)
        a, b = Kredensial.objects.get(faskes=self.klinik), Kredensial.objects.get(faskes=self.rs_nama)
        self.assertEqual((a.jenis_formulir, a.dasar_formulir), ("RS", "TERVERIFIKASI"))
        self.assertEqual((b.jenis_formulir, b.dasar_formulir, b.jenis_faskes_snapshot), ("PRATAMA", "TERVERIFIKASI", "PUSKESMAS"))

    def test_dropdown_dan_api_tetap_bentuk_pr24_dengan_info_routing(self):
        hasil = {r["kode"]: r for r in self.api()}
        self.assertEqual(set(hasil), {"UJI-001", "UJI-RS", "UJI-NON", "N-RS", "N-KLN", "N-PKM", "N-PKM2", "N-PLS", "N-AMB"})
        self.assertEqual(hasil["N-KLN"]["formulir"], klasifikasi.FORMULIR_PRATAMA)
        self.assertTrue(hasil["N-KLN"]["bisa_dibuat"])
        self.assertEqual(hasil["N-RS"]["formulir"], klasifikasi.FORMULIR_RS)
        self.assertFalse(hasil["N-AMB"]["bisa_dibuat"])
        self.assertIn("bertentangan", hasil["N-AMB"]["keterangan"])
        for baris in hasil.values():  # kunci respons sama seperti PR24 saat saklar routing hidup
            self.assertEqual(
                set(baris),
                {"id", "nama", "kode", "label", "jenis", "jenis_label", "terverifikasi", "formulir", "formulir_label", "bisa_dibuat", "keterangan"},
            )

    def test_halaman_buat_draft_tidak_berubah_strukturnya(self):
        response = self.client.get(reverse("kredensial:baru"))
        for urutan in ('name="wilayah"', 'name="kantor"', 'name="faskes"', 'name="kode_faskes"', 'name="periode"'):
            self.assertContains(response, urutan)
        isi = response.content.decode()
        self.assertEqual(
            [isi.index(u) for u in ('name="wilayah"', 'name="kantor"', 'name="faskes"', 'name="kode_faskes"', 'name="periode"')],
            sorted(isi.index(u) for u in ('name="wilayah"', 'name="kantor"', 'name="faskes"', 'name="kode_faskes"', 'name="periode"')),
        )
        self.assertContains(response, "Buat Draft Kredensial")

    def test_periode_yang_sama_membuat_pengajuan_baru_dengan_routing_sama(self):
        self.kirim(self.klinik)
        response = self.kirim(self.klinik)
        self.assertEqual(response.status_code, 302)
        daftar = Kredensial.objects.filter(faskes=self.klinik).order_by("versi")
        self.assertEqual([k.versi for k in daftar], [1, 2])
        self.assertEqual({(k.jenis_formulir, k.dasar_formulir) for k in daftar}, {(daftar[0].jenis_formulir, daftar[0].dasar_formulir)})


@ROUTING_NAMA
class AksesFormulirSalahTests(RoutingBase):
    """Backend menolak membuka/menyimpan formulir yang bukan milik kredensial (404), termasuk POST langsung."""

    def setUp(self):
        self.k_rs = kredensial_services.buat_kredensial(faskes=self.faskes_nama("RSUD UJI", kode="N-RS"), periode=2026)
        self.k_pratama = kredensial_services.buat_kredensial(faskes=self.faskes_nama("KLINIK UJI", kode="N-KLN"), periode=2026)
        self.k_default = kredensial_services.buat_kredensial(faskes=self.faskes_nama("SENTOSA", kode="N-PLS"), periode=2026)

    def test_kredensial_pratama_menolak_semua_endpoint_rs(self):
        pk = self.k_pratama.pk
        for nama in ("kredensial:identitas", "kredensial:legalitas", "kredensial:review"):
            with self.subTest(url=nama):
                self.assertEqual(self.client.get(reverse(nama, args=[pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("kredensial:identitas", args=[pk]), {"aksi": "draft"}).status_code, 404)
        self.assertEqual(self.client.get(f"/kredensial/{pk}/sdm/").status_code, 404)
        self.assertEqual(self.client.get(f"/kredensial/{pk}/sarana-prasarana/").status_code, 404)
        self.assertEqual(self.client.get(reverse("kredensial:detail", args=[pk]), follow=False).status_code, 302)  # ke hasil Pratama

    def test_kredensial_rs_dan_default_menolak_endpoint_pratama(self):
        for k in (self.k_rs, self.k_default):
            for nama in ("pratama:formulir", "pratama:hasil"):
                with self.subTest(kredensial=k.pk, url=nama):
                    self.assertEqual(self.client.get(reverse(nama, args=[k.pk])).status_code, 404)
            self.assertEqual(self.client.post(reverse("pratama:formulir", args=[k.pk]), {"aksi": "draft", "revisi": 0}).status_code, 404)

    def test_kredensial_rs_dari_nama_tetap_berfungsi_penuh(self):
        for k in (self.k_rs, self.k_default):
            for nama in ("kredensial:detail", "kredensial:identitas", "kredensial:legalitas", "kredensial:review"):
                self.assertEqual(self.client.get(reverse(nama, args=[k.pk])).status_code, 200, nama)
            self.assertEqual(self.client.get(f"/kredensial/{k.pk}/sdm/").status_code, 200)

    def test_hapus_draft_rs_tetap_dan_pratama_tidak_dapat_dihapus(self):
        self.assertIsNone(kredensial_services.alasan_tidak_bisa_dihapus(Kredensial.objects.get(pk=self.k_rs.pk)))
        self.assertIn("Pratama", kredensial_services.alasan_tidak_bisa_dihapus(Kredensial.objects.get(pk=self.k_pratama.pk)))

    def test_constraint_database_dasar_formulir(self):
        k = Kredensial.objects.get(pk=self.k_pratama.pk)
        for kolom, nilai in (("dasar_formulir", "TEBAKAN"),):
            with self.subTest(kolom=kolom), self.assertRaises(IntegrityError), transaction.atomic():
                Kredensial.objects.filter(pk=k.pk).update(**{kolom: nilai})
        with self.assertRaises(IntegrityError), transaction.atomic():  # DEFAULT_RS hanya untuk formulir RS
            Kredensial.objects.filter(pk=k.pk).update(dasar_formulir="DEFAULT_RS")


@ROUTING_NAMA
class SimpanDanKunciPratamaDariNamaTests(RoutingBase):
    def setUp(self):
        self.faskes = self.faskes_nama("KLINIK UJI", kode="N-KLN")
        self.kredensial = kredensial_services.buat_kredensial(faskes=self.faskes, periode=2026)
        self.url = reverse("pratama:formulir", args=[self.kredensial.pk])

    def segar(self):
        return Kredensial.objects.select_related("faskes", "pratama").get(pk=self.kredensial.pk)

    def simpan_draft(self):
        revisi = self.segar().pratama.revisi
        return self.client.post(self.url, {"aksi": "draft", "revisi": revisi, "email": "uji@contoh.test"})

    def test_formulir_terbuka_dengan_penjelasan_dan_jenis_terkunci(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bukan klasifikasi resmi")
        self.assertContains(response, "Klinik")
        self.assertTrue(response.context["form"].fields["jenis"].disabled)

    def test_draft_tersimpan_walau_master_masih_belum_diverifikasi(self):
        self.assertEqual(self.simpan_draft().status_code, 302)
        self.assertEqual(self.segar().pratama.revisi, 1)
        self.assertEqual(self.segar().faskes.jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertContains(self.client.get(reverse("pratama:hasil", args=[self.kredensial.pk])), "bukan klasifikasi resmi")

    def test_jenis_tidak_dapat_diganti_lewat_post(self):
        data = {"aksi": "draft", "revisi": 0, "jenis": "PUSKESMAS", "nama": "NAMA LAIN"}
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 200)  # form dirender ulang dengan galat
        self.assertEqual(self.segar().jenis_faskes_snapshot, "KLINIK")
        self.assertEqual(self.segar().pratama.revisi, 0)

    def test_klasifikasi_resmi_sama_dengan_snapshot_tetap_dapat_diedit(self):
        Faskes.objects.filter(pk=self.faskes.pk).update(jenis_faskes=JenisFaskes.KLINIK)
        self.assertTrue(pratama_services.boleh_edit(self.segar()))
        self.assertEqual(self.simpan_draft().status_code, 302)

    def test_klasifikasi_resmi_bertentangan_mengunci_pengisian_tanpa_mengubah_histori(self):
        self.simpan_draft()
        sebelum = list(Kredensial.objects.filter(pk=self.kredensial.pk).values())
        Faskes.objects.filter(pk=self.faskes.pk).update(jenis_faskes=JenisFaskes.RUMAH_SAKIT)
        k = self.segar()
        self.assertFalse(pratama_services.klasifikasi_konsisten(k))
        self.assertFalse(pratama_services.boleh_edit(k))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        hasil = self.client.get(reverse("pratama:hasil", args=[self.kredensial.pk]))
        self.assertEqual(hasil.status_code, 200)
        self.assertContains(hasil, "Klasifikasi master telah berubah")
        self.assertEqual(list(Kredensial.objects.filter(pk=self.kredensial.pk).values()), sebelum)

    def test_pratama_mati_hasil_tetap_terbaca(self):
        self.simpan_draft()
        with override_settings(FORMULIR_PRATAMA_AKTIF=False):
            self.assertEqual(self.client.get(self.url).status_code, 404)
            self.assertEqual(self.client.get(reverse("pratama:hasil", args=[self.kredensial.pk])).status_code, 200)


class AdministrasiTidakTerlewatiTests(RoutingBase):
    """Routing nama tidak membuka atau melonggarkan otorisasi pengelolaan klasifikasi."""

    @ROUTING_NAMA
    @override_settings(AUTH_WAJIB=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=False)
    def test_routing_nama_tidak_membuka_pengelolaan(self):
        faskes = self.faskes_nama("KLINIK UJI")
        self.client.force_login(petugas())
        self.assertEqual(self.client.get(reverse("faskes:klasifikasi", args=[faskes.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("faskes:daftar_klasifikasi")).status_code, 404)

    @ROUTING_NAMA
    @override_settings(AUTH_WAJIB=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True)
    def test_pengelolaan_tetap_butuh_izin_eksplisit(self):
        from django.contrib.auth import get_user_model

        faskes = self.faskes_nama("KLINIK UJI")
        self.client.force_login(get_user_model().objects.create_user("biasa", password="x"))
        self.assertEqual(self.client.get(reverse("faskes:klasifikasi", args=[faskes.pk])).status_code, 403)
        self.assertEqual(Faskes.objects.get(pk=faskes.pk).jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    @ROUTING_NAMA
    def test_nama_tidak_mengisi_pilihan_jenis_pada_halaman_klasifikasi(self):
        with override_settings(AUTH_WAJIB=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True):
            faskes = self.faskes_nama("KLINIK PUSKESMAS UJI")
            self.client.force_login(petugas())
            response = self.client.get(reverse("faskes:klasifikasi", args=[faskes.pk]))
            self.assertIsNone(response.context["form"]["jenis"].value())


@ROUTING_NAMA
class LaporanRoutingNamaTests(RoutingBase):
    def setUp(self):
        self.faskes_nama("RSUD A", kode="L-1")
        self.faskes_nama("KLINIK B", kode="L-2")
        self.faskes_nama("PUSKESMAS C", kode="L-3")
        self.faskes_nama("SENTOSA", kode="L-4")
        self.faskes_nama("KLINIK RS D", kode="L-5")
        self.faskes_nama("BALAI PENGOBATAN E", kode="L-6")
        self.faskes_nama("KLINIK F", jenis=JenisFaskes.RUMAH_SAKIT, kode="L-7")
        self.faskes_nama("PRAKTIK DOKTER BERSAMA G", kode="L-8")
        self.faskes_nama("POLIKLINIK H", kode="L-9")
        self.sebelum = list(Faskes.objects.order_by("pk").values())

    def jalankan(self, *args):
        out = StringIO()
        call_command("laporan_routing_nama", *args, stdout=out)
        return out.getvalue()

    def test_laporan_read_only_dan_tidak_bergantung_saklar(self):
        for ctx in (ROUTING_NAMA, SEMUA_FLAG_MATI):
            with ctx:
                out = self.jalankan("--daftar")
                self.assertIn("Kasus ambigu (nama bertentangan, jenis belum diverifikasi): 2", out)  # L-5 + fixture "FASKES NON RS"
                self.assertIn("[AMBIGU] L-5", out)
                self.assertIn("Konflik nama vs klasifikasi resmi (klasifikasi resmi dipakai): 1", out)
                self.assertIn("[KONFLIK] L-7", out)
                self.assertNotIn("[KATA-KUNCI-LAIN] L-6", out)
                self.assertNotIn("[KATA-KUNCI-LAIN] L-8", out)
                self.assertIn("[KATA-KUNCI-LAIN] L-9", out)
                self.assertIn("belum diverifikasi -> PRATAMA (NAMA): 4", out)
                self.assertIn("belum diverifikasi -> RS (DEFAULT_RS)", out)
        self.assertEqual(list(Faskes.objects.order_by("pk").values()), self.sebelum)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_tanpa_daftar_tidak_mencetak_nama_faskes(self):
        self.assertNotIn("KLINIK RS D", self.jalankan())
