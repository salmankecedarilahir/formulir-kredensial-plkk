"""Integrasi Tahap 5 dengan Tahap 1-4: alur Identitas -> Legalitas -> SDM -> Sarpras, stepper, aturan SDM
yang tidak berubah, dan migrasi baris Aspek Sarpras untuk kredensial lama. Semua data fiktif."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from apps.kredensial.models import ITEM_LEGALITAS, Kredensial, StatusKredensial
from apps.kredensial.tests.base import IDENTITAS_LENGKAP
from apps.ocr.parser_daftar_dokter import parse_baris
from apps.sarpras.models import AspekSarpras
from apps.scoring import sdm as aturan_sdm
from apps.sdm import katalog as katalog_sdm
from apps.sdm import services as sdm_services
from apps.sdm.models import AspekSDM, JawabanSDM
from apps.sdm.tests.base import SDMTestMixin, daftar_dokter_umum, jawaban_manual

from .base import jawaban_maks


def pesan(response):
    return [m.message for m in response.context["messages"]]


class AlurTahap1Sampai5Tests(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        pk = self.kredensial.pk
        self.url_identitas = reverse("kredensial:identitas", args=[pk])
        self.url_legalitas = reverse("kredensial:legalitas", args=[pk])
        self.url_sdm = reverse("sdm:sdm", args=[pk])
        self.url_sarpras = reverse("sarpras:sarpras", args=[pk])
        self.url_detail = reverse("kredensial:detail", args=[pk])

    def _sdm(self, aksi="simpan_lanjut", **kwargs):
        data = {f"sdm-{k}": v for k, v in jawaban_manual().items()}
        return self.client.post(self.url_sdm, {"aksi": aksi, **data}, **kwargs)

    def test_alur_lengkap_sampai_sarpras_dan_stepper_1_sampai_4(self):
        # 1. Identitas -> Legalitas
        response = self.client.post(self.url_identitas, {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP})
        self.assertRedirects(response, self.url_legalitas)
        # 2. Legalitas (8 butir Tidak; tidak butuh dokumen) -> SDM, pesan Tahap 3 tidak berubah
        data = {f"legalitas-{nama}": "TIDAK" for nama in ITEM_LEGALITAS}
        response = self.client.post(self.url_legalitas, {"aksi": "simpan_lanjut", **data}, follow=True)
        self.assertEqual(response.redirect_chain, [(self.url_sdm, 302)])
        self.assertEqual(pesan(response), ["Data Legalitas berhasil disimpan. Lanjutkan pengisian Aspek SDM."])
        # 3. SDM valid -> Sarana & Prasarana
        self.finalkan()
        response = self._sdm(follow=True)
        self.assertEqual(response.redirect_chain, [(self.url_sarpras, 302)])
        self.assertEqual(pesan(response), ["Data SDM berhasil disimpan. Lanjutkan pengisian Aspek Sarana dan Prasarana."])
        self.assertEqual(AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a, 17)
        langkah = response.context["langkah"]
        self.assertEqual([l["selesai"] for l in langkah], [True, True, True, False, False, False])
        self.assertEqual([l["aktif"] for l in langkah], [False, False, False, True, False, False])
        # 4. Sarana & Prasarana -> Aspek Lainnya (Tahap 6)
        data = {f"sarpras-{k}": v for k, v in jawaban_maks().items()}
        response = self.client.post(self.url_sarpras, {"aksi": "simpan_lanjut", **data}, follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk]), 302)])
        self.assertEqual(pesan(response), ["Data Sarana dan Prasarana berhasil disimpan. Lanjutkan pengisian Aspek Lainnya."])
        langkah = response.context["langkah"]
        self.assertEqual([l["selesai"] for l in langkah], [True, True, True, True, False, False])
        self.assertEqual([l["keterangan"] for l in langkah], ["Lengkap"] * 4 + ["Belum lengkap", "Belum siap dinilai"])
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        self.assertEqual(AspekSarpras.objects.get(kredensial=self.kredensial).nilai_aspek_b, 57)
        self.assertEqual(AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a, 17)  # SDM tidak tersentuh

    def test_sdm_tidak_valid_tidak_menuju_sarpras(self):
        self.finalkan(daftar_dokter_umum(0))
        response = self._sdm()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, sdm_services.PESAN_JUMLAH_UMUM_KONFIRMASI)  # pesan netral, kondisi tetap menolak
        self.assertNotContains(response, "tepat 6")
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a)

    def test_sdm_draft_tetap_di_halaman_sdm(self):
        response = self._sdm(aksi="simpan_draft")
        self.assertRedirects(response, self.url_sdm)


class AturanSDMTidakBerubahTests(TestCase):
    """Regresi singkat aturan Tahap 4 (rinciannya tetap diuji di apps/sdm/tests)."""

    def test_dokter_umum_0_perlu_konfirmasi_dan_6_atau_lebih_bernilai_2(self):
        nilai, status, _ = aturan_sdm.nilai_jumlah_dokter_umum(0)
        self.assertEqual((nilai, status), (None, aturan_sdm.STATUS_PERLU_KONFIRMASI))
        self.assertEqual(aturan_sdm.nilai_jumlah_dokter_umum(6)[:2], (2, aturan_sdm.STATUS_FINAL))  # keputusan pemilik produk: >= 6
        self.assertEqual(aturan_sdm.nilai_jumlah_dokter_umum(5)[:2], (1, aturan_sdm.STATUS_FINAL))
        self.assertEqual(aturan_sdm.nilai_jumlah_dokter_umum(7)[:2], (2, aturan_sdm.STATUS_FINAL))

    def test_subtotal_sdm_maksimum_tetap_33(self):
        hasil = aturan_sdm.hitung_nilai_aspek_sdm(
            jumlah_dokter_umum=7,
            jumlah_per_spesialisasi={kode: 1 for kode in katalog_sdm.KODE_SPESIALISASI_RESMI},
            spesialisasi_resmi=katalog_sdm.SPESIALISASI_RESMI,
            jawaban_manual=[(nama, nama, JawabanSDM.YA, "Ya") for nama in katalog_sdm.ITEM_MANUAL],
        )
        self.assertEqual(hasil.nilai_aspek, 33)

    def test_drg_bukan_dokter_umum_dan_sp_bm_bedah_mulut(self):
        self.assertEqual(parse_baris("1 drg. Gigi Fiktif")["kategori"], katalog_sdm.DOKTER_LAINNYA)
        bm = parse_baris("2 drg. Mulut Fiktif, Sp.BM")
        self.assertEqual((bm["kategori"], bm["spesialisasi"]), (katalog_sdm.DOKTER_SPESIALIS, "BEDAH_MULUT"))
        self.assertEqual(parse_baris("3 drg. Mulut Fiktif, Sp.BMM")["spesialisasi"], "BEDAH_MULUT")


class MigrasiKredensialLamaTests(TransactionTestCase):
    """sarpras.0002 membuat baris Aspek Sarpras kosong untuk kredensial yang sudah ada sebelum Tahap 5."""

    sebelum = [("sarpras", None)]
    sesudah = [("sarpras", "0002_aspek_sarpras_kredensial_lama")]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_kredensial_lama_mendapat_aspek_sarpras_belum_dijawab(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.sebelum)
        lama = executor.loader.project_state([("kredensial", "0003_aspek_legalitas")]).apps
        Wilayah = lama.get_model("faskes", "Wilayah")
        Faskes = lama.get_model("faskes", "Faskes")
        Kredensial = lama.get_model("kredensial", "Kredensial")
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

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.sesudah)
        baru = executor.loader.project_state(self.sesudah).apps
        AspekSarprasLama = baru.get_model("sarpras", "AspekSarpras")
        baris = AspekSarprasLama.objects.filter(kredensial_id__in=pk)
        self.assertEqual(baris.count(), 2)
        for aspek in baris:
            self.assertEqual({getattr(aspek, kode) for kode in AspekSarpras.ITEM}, {"BELUM_DIJAWAB"})
            self.assertIsNone(aspek.nilai_aspek_b)
