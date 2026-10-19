"""Integrasi Tahap 6 dengan Tahap 1-5: alur Identitas -> ... -> Sarpras -> Aspek Lainnya, stepper, aturan
Tahap 3-5 yang tidak berubah, dan migrasi baris Aspek Lainnya untuk kredensial lama. Semua data fiktif."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from apps.aspek_lainnya.models import AspekLainnya, LogAspekLainnya
from apps.kredensial import legalitas
from apps.kredensial.models import ITEM_LEGALITAS, AspekLegalitas, Kredensial, StatusKredensial
from apps.kredensial.tests.base import IDENTITAS_LENGKAP
from apps.sarpras import katalog as katalog_sarpras
from apps.sarpras import services as sarpras_services
from apps.sarpras.models import AspekSarpras, LogSarpras
from apps.sarpras.tests.base import jawaban_maks as sarpras_maks
from apps.sarpras.tests.base import jawaban_min as sarpras_min
from apps.scoring import sdm as aturan_sdm
from apps.sdm import katalog as katalog_sdm
from apps.sdm import services as sdm_services
from apps.sdm.models import AspekSDM, JawabanSDM
from apps.sdm.tests.base import SDMTestMixin, jawaban_manual, teks_daftar

from .base import jawaban_maks


def pesan(response):
    return [m.message for m in response.context["messages"]]


class AlurTahap1Sampai6Tests(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        pk = self.kredensial.pk
        self.url_identitas = reverse("kredensial:identitas", args=[pk])
        self.url_legalitas = reverse("kredensial:legalitas", args=[pk])
        self.url_sdm = reverse("sdm:sdm", args=[pk])
        self.url_sarpras = reverse("sarpras:sarpras", args=[pk])
        self.url_lainnya = reverse("aspek_lainnya:aspek_lainnya", args=[pk])
        self.url_detail = reverse("kredensial:detail", args=[pk])

    def _sampai_sdm(self):
        # follow=True: pesan flash tiap langkah ikut terkonsumsi.
        response = self.client.post(self.url_identitas, {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP}, follow=True)
        self.assertEqual(response.redirect_chain, [(self.url_legalitas, 302)])
        data = {f"legalitas-{nama}": "TIDAK" for nama in ITEM_LEGALITAS}
        response = self.client.post(self.url_legalitas, {"aksi": "simpan_lanjut", **data}, follow=True)
        self.assertEqual(response.redirect_chain, [(self.url_sdm, 302)])
        self.finalkan()
        data = {f"sdm-{k}": v for k, v in jawaban_manual().items()}
        response = self.client.post(self.url_sdm, {"aksi": "simpan_lanjut", **data}, follow=True)
        self.assertEqual(response.redirect_chain, [(self.url_sarpras, 302)])

    def test_alur_lengkap_sampai_aspek_lainnya_dan_stepper(self):
        self._sampai_sdm()
        # 4. Sarana & Prasarana -> Aspek Lainnya (bukan lagi kembali ke ringkasan)
        data = {f"sarpras-{k}": v for k, v in sarpras_maks().items()}
        response = self.client.post(self.url_sarpras, {"aksi": "simpan_lanjut", **data}, follow=True)
        self.assertEqual(response.redirect_chain, [(self.url_lainnya, 302)])
        self.assertEqual(pesan(response), ["Data Sarana dan Prasarana berhasil disimpan. Lanjutkan pengisian Aspek Lainnya."])
        self.assertNotIn("Aspek Lainnya belum tersedia", response.content.decode())
        langkah = response.context["langkah"]
        self.assertEqual([l["selesai"] for l in langkah], [True, True, True, True, False, False])
        self.assertEqual([l["aktif"] for l in langkah], [False, False, False, False, True, False])

        # 5. Aspek Lainnya -> Review (Tahap 7)
        data = {f"lainnya-{k}": v for k, v in jawaban_maks().items()}
        response = self.client.post(self.url_lainnya, {"aksi": "simpan_lanjut", **data}, follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("kredensial:review", args=[self.kredensial.pk]), 302)])
        self.assertEqual(pesan(response), ["Data Aspek Lainnya berhasil disimpan. Lanjutkan ke Review."])
        langkah = response.context["langkah"]
        self.assertEqual([l["selesai"] for l in langkah], [True] * 6)
        self.assertEqual([l["keterangan"] for l in langkah], ["Lengkap"] * 5 + ["Siap dinilai"])
        self.assertEqual([l["tersedia"] for l in langkah], [True] * 6)

        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        self.assertEqual(AspekLainnya.objects.get(kredensial=self.kredensial).nilai_aspek_c, 8)
        # Tahap sebelumnya tidak tersentuh.
        self.assertEqual(AspekSarpras.objects.get(kredensial=self.kredensial).nilai_aspek_b, 57)
        self.assertEqual(AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a, 17)
        self.assertEqual(set(AspekLegalitas.objects.get(kredensial=self.kredensial).jawaban().values()), {"TIDAK"})
        self.assertTrue(legalitas.legalitas_lengkap(Kredensial.objects.get(pk=self.kredensial.pk)))

    def test_sarpras_tidak_lengkap_tidak_menuju_aspek_lainnya(self):
        data = {f"sarpras-{k}": v for k, v in sarpras_maks(genset="BELUM_DIJAWAB").items() if v != "BELUM_DIJAWAB"}
        response = self.client.post(self.url_sarpras, {"aksi": "simpan_lanjut", **data})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(AspekSarpras.objects.get(kredensial=self.kredensial).nilai_aspek_b)

    def test_sarpras_draft_tetap_di_halaman_sarpras(self):
        response = self.client.post(self.url_sarpras, {"aksi": "simpan_draft"})
        self.assertRedirects(response, self.url_sarpras)


class RegresiSarprasTests(SDMTestMixin, TestCase):
    """Aturan Tahap 5 tidak berubah oleh Tahap 6."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.url_sarpras = reverse("sarpras:sarpras", args=[self.kredensial.pk])

    def test_42_butir_dan_maksimum_b_57(self):
        self.assertEqual(len(katalog_sarpras.ITEM), 42)
        self.assertEqual(katalog_sarpras.NILAI_MAKS, 57)
        aspek = sarpras_services.simpan_aspek_sarpras(self.kredensial, sarpras_maks(), oleh=self.admin, lengkap=True)
        self.assertEqual(aspek.nilai_aspek_b, 57)

    def test_tempat_parkir_satu_pilihan_0_1_1_2(self):
        parkir = katalog_sarpras.BUTIR["tempat_parkir"]
        self.assertEqual([p.nilai for p in parkir.pilihan], [0, 1, 1, 2])
        for kode, nilai in (("TIDAK_ADA", 0), ("RODA_DUA", 1), ("RODA_EMPAT", 1), ("RODA_DUA_DAN_EMPAT", 2)):
            hasil = sarpras_services.evaluasi_sarpras(jawaban=sarpras_min(tempat_parkir=kode))
            self.assertEqual(hasil.nilai_aspek, nilai)

    def test_post_ganda_tempat_parkir_tetap_ditolak(self):
        dasar = {f"sarpras-{k}": v for k, v in sarpras_min().items()}
        response = self.client.post(
            self.url_sarpras, {**dasar, "aksi": "simpan_lanjut", "sarpras-tempat_parkir": ["RODA_DUA", "RODA_EMPAT"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors, {"tempat_parkir": ["Pilihan tidak valid."]})
        self.assertIsNone(AspekSarpras.objects.get(kredensial=self.kredensial).nilai_aspek_b)
        self.assertFalse(LogSarpras.objects.exists())


class RegresiSDMTests(SDMTestMixin, TestCase):
    """Aturan Tahap 4 tidak berubah oleh Tahap 6 (rinciannya tetap diuji di apps/sdm/tests)."""

    def test_subtotal_sdm_maksimum_tetap_33(self):
        hasil = aturan_sdm.hitung_nilai_aspek_sdm(
            jumlah_dokter_umum=7,
            jumlah_per_spesialisasi={kode: 1 for kode in katalog_sdm.KODE_SPESIALISASI_RESMI},
            spesialisasi_resmi=katalog_sdm.SPESIALISASI_RESMI,
            jawaban_manual=[(nama, nama, JawabanSDM.YA, "Ya") for nama in katalog_sdm.ITEM_MANUAL],
        )
        self.assertEqual(hasil.nilai_aspek, 33)

    def test_dokter_umum_0_perlu_konfirmasi_dan_6_atau_lebih_bernilai_2(self):
        nilai, status, _ = aturan_sdm.nilai_jumlah_dokter_umum(0)
        self.assertEqual((nilai, status), (None, aturan_sdm.STATUS_PERLU_KONFIRMASI))
        self.assertEqual(aturan_sdm.nilai_jumlah_dokter_umum(6)[:2], (2, aturan_sdm.STATUS_FINAL))  # keputusan pemilik produk: >= 6
        self.assertEqual(aturan_sdm.nilai_jumlah_dokter_umum(5)[:2], (1, aturan_sdm.STATUS_FINAL))
        self.assertEqual(aturan_sdm.nilai_jumlah_dokter_umum(7)[:2], (2, aturan_sdm.STATUS_FINAL))

    def test_drg_bukan_dokter_umum_dan_sp_bm_bmm_bedah_mulut_setelah_final(self):
        final = self.finalkan(
            teks_daftar("dr. Andi Fiktif", "drg. Gigi Contoh", "drg. Bayu Sintetis, Sp.BM", "drg. Sinta Uji, Sp.BMM")
        )
        self.assertEqual(final.ringkasan["dokter_umum"], 1)  # drg tidak menjadi dokter umum
        self.assertEqual(final.ringkasan["per_spesialisasi"]["BEDAH_MULUT"], 2)
        hasil = sdm_services.evaluasi_sdm(self.kredensial, jawaban=jawaban_manual(JawabanSDM.TIDAK))
        butir = {b.kode: b for b in hasil.butir}
        self.assertEqual(butir["jumlah_dokter_umum"].nilai, 1)
        self.assertEqual(butir["spesialis_BEDAH_MULUT"].nilai, 1)


class RegresiLegalitasTests(SDMTestMixin, TestCase):
    """Aturan Tahap 3 tidak berubah: 8 butir, Ya pada izin tanpa dokumen terverifikasi ditolak."""

    def test_8_butir_dan_ya_tanpa_dokumen_ditolak(self):
        self.assertEqual(len(ITEM_LEGALITAS), 8)
        jawaban = {nama: "TIDAK" for nama in ITEM_LEGALITAS}
        self.assertEqual(legalitas.validasi_jawaban(jawaban, self.kredensial, lengkap=True), {})
        jawaban[legalitas.BUTIR_IZIN] = "YA"
        self.assertIn(legalitas.BUTIR_IZIN, legalitas.validasi_jawaban(jawaban, self.kredensial, lengkap=True))


class KredensialBaruTests(SDMTestMixin, TestCase):
    def test_buat_kredensial_membuat_baris_aspek_lainnya_kosong(self):
        kredensial = self.buat_kredensial(periode=2030)
        aspek = AspekLainnya.objects.get(kredensial=kredensial)
        self.assertEqual(set(aspek.jawaban().values()), {"BELUM_DIJAWAB"})
        self.assertIsNone(aspek.nilai_aspek_c)
        self.assertFalse(LogAspekLainnya.objects.filter(kredensial=kredensial).exists())


class MigrasiKredensialLamaTests(TransactionTestCase):
    """aspek_lainnya.0002 membuat baris Aspek Lainnya kosong untuk kredensial yang sudah ada sebelum Tahap 6,
    tanpa mengubah data Tahap 1-5."""

    sebelum = [("aspek_lainnya", None)]
    sesudah = [("aspek_lainnya", "0002_aspek_lainnya_kredensial_lama")]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_kredensial_lama_mendapat_aspek_lainnya_belum_dijawab(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.sebelum)
        lama = executor.loader.project_state([("sarpras", "0002_aspek_sarpras_kredensial_lama")]).apps
        Wilayah = lama.get_model("faskes", "Wilayah")
        Faskes = lama.get_model("faskes", "Faskes")
        Kredensial = lama.get_model("kredensial", "Kredensial")
        AspekSarprasLama = lama.get_model("sarpras", "AspekSarpras")
        wilayah = Wilayah.objects.create(nama="WILAYAH FIKTIF")
        faskes = Faskes.objects.create(wilayah=wilayah, kode_faskes="F001", nama_faskes="RS Fiktif Lama")
        pk = [
            Kredensial.objects.create(
                faskes=faskes,
                periode=periode,
                versi=1,
                status="IN_PROGRESS",
                nama_faskes_snapshot="RS Fiktif Lama",
                kode_faskes_snapshot="F001",
                wilayah_snapshot="WILAYAH FIKTIF",
            ).pk
            for periode in (2025, 2026)
        ]
        AspekSarprasLama.objects.create(kredensial_id=pk[0], genset="YA", nilai_aspek_b=2)
        sebelum = list(Kredensial.objects.order_by("pk").values())

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.sesudah)
        baru = executor.loader.project_state([*self.sesudah, ("sarpras", "0002_aspek_sarpras_kredensial_lama")]).apps
        AspekLainnyaLama = baru.get_model("aspek_lainnya", "AspekLainnya")
        baris = AspekLainnyaLama.objects.filter(kredensial_id__in=pk)
        self.assertEqual(baris.count(), 2)
        for aspek in baris:
            self.assertEqual({getattr(aspek, kode) for kode in AspekLainnya.ITEM}, {"BELUM_DIJAWAB"})
            self.assertIsNone(aspek.nilai_aspek_c)
        # Data Tahap 1-5 tidak berubah.
        self.assertEqual(list(baru.get_model("kredensial", "Kredensial").objects.order_by("pk").values()), sebelum)
        sarpras = baru.get_model("sarpras", "AspekSarpras").objects.get(kredensial_id=pk[0])
        self.assertEqual((sarpras.genset, sarpras.nilai_aspek_b), ("YA", 2))
