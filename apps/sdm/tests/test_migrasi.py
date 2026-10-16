"""Migrasi MAJU 0003 (sdm) dan 0006 (documents) di atas data lama.

Perubahan skema hanya penambahan (kolom jumlah_* nullable + jenis dokumen REKAP_SIP_DOKTER). Credential lama
dengan daftar dokter FINAL, kandidat, snapshot, dan dokumen harus tetap utuh, tetap dikenali sebagai alur lama,
dan nilainya tidak berubah.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

SEBELUM = [("documents", "0005_daftar_dokter_aktif"), ("sdm", "0002_aspek_sdm_kredensial_lama")]


class MigrasiMajuDataLamaTests(TransactionTestCase):
    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(SEBELUM)  # kembali ke skema SEBELUM fitur input jumlah (hanya membuka 0003 sdm & 0006 documents)
        apps_lama = executor.loader.project_state(SEBELUM).apps
        self.addCleanup(self._kembalikan_skema_terbaru)

        Wilayah = apps_lama.get_model("faskes", "Wilayah")
        Faskes = apps_lama.get_model("faskes", "Faskes")
        Kredensial = apps_lama.get_model("kredensial", "Kredensial")
        AspekSDM = apps_lama.get_model("sdm", "AspekSDM")
        Verifikasi = apps_lama.get_model("sdm", "VerifikasiDaftarDokter")
        Kandidat = apps_lama.get_model("sdm", "KandidatDokter")
        Dokter = apps_lama.get_model("sdm", "DokterTerverifikasi")
        Dokumen = apps_lama.get_model("documents", "Dokumen")

        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        self.pk = {}
        for kode, nama in (("M001", "RS Lama Fiktif"), ("M002", "RS Draft Kosong Fiktif")):
            faskes = Faskes.objects.create(wilayah=wilayah, kode_faskes=kode, nama_faskes=nama)
            self.pk[kode] = Kredensial.objects.create(
                faskes=faskes, periode=2026, nama_faskes_snapshot=nama, kode_faskes_snapshot=kode, wilayah_snapshot="DKI JAKARTA"
            ).pk

        lama = Kredensial.objects.get(pk=self.pk["M001"])
        dokumen = Dokumen.objects.create(
            kredensial=lama, jenis="DAFTAR_DOKTER_AKTIF", file="daftar_dokter/lama.pdf", nama_file_asli="daftar.pdf",
            tipe_file="PDF", ukuran_byte=10, sha256="0" * 64,
        )  # fmt: skip
        kandidat = [
            Kandidat.objects.create(kredensial=lama, dokumen=dokumen, sumber="OCR", nama=f"dr. Lama {i}", kategori="DOKTER_UMUM")
            for i in range(3)
        ]
        kandidat.append(
            Kandidat.objects.create(
                kredensial=lama, dokumen=dokumen, sumber="OCR", nama="dr. Spesialis Lama", kategori="DOKTER_SPESIALIS", spesialisasi="MATA"
            )
        )
        tahap_1 = Verifikasi.objects.create(kredensial=lama, tahap="TAHAP_1")
        final = Verifikasi.objects.create(kredensial=lama, tahap="FINAL", berdasarkan=tahap_1)
        for k in kandidat:
            Dokter.objects.create(
                verifikasi=final, kandidat=k, dokumen=dokumen, sumber="OCR", nama=k.nama, kategori=k.kategori,
                spesialisasi=k.spesialisasi, status_aktif=True, status_kandidat="DIPAKAI", diedit_manual=False,
            )  # fmt: skip
        AspekSDM.objects.create(
            kredensial=lama, daftar_final=final, verifikasi_tahap_1=tahap_1, daftar_final_dinilai=final, nilai_aspek_a=17, apoteker="YA"
        )
        AspekSDM.objects.create(kredensial_id=self.pk["M002"])  # draft kosong tanpa data dokter
        self.jumlah_kandidat, self.id_final = len(kandidat), final.pk

    def _kembalikan_skema_terbaru(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def migrasi_maju(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_data_lama_utuh_dan_tetap_alur_lama_setelah_migrasi_maju(self):
        self.migrasi_maju()

        from apps.documents.models import Dokumen, JenisDokumen
        from apps.sdm import katalog, services
        from apps.sdm.models import AspekSDM, DokterTerverifikasi, KandidatDokter, VerifikasiDaftarDokter

        lama = AspekSDM.objects.get(kredensial_id=self.pk["M001"])
        self.assertEqual(lama.nilai_aspek_a, 17)
        self.assertEqual(lama.apoteker, "YA")
        self.assertEqual(lama.daftar_final_id, self.id_final)
        self.assertTrue(all(v is None for v in lama.jumlah().values()))  # kolom baru kosong, tidak diisi migrasi
        self.assertTrue(lama.memakai_daftar_dokter)  # tetap alur lama
        self.assertEqual(KandidatDokter.objects.filter(kredensial_id=self.pk["M001"]).count(), self.jumlah_kandidat)
        self.assertEqual(VerifikasiDaftarDokter.objects.filter(kredensial_id=self.pk["M001"]).count(), 2)
        self.assertEqual(DokterTerverifikasi.objects.filter(verifikasi_id=self.id_final).count(), self.jumlah_kandidat)
        self.assertEqual(Dokumen.objects.filter(kredensial_id=self.pk["M001"], jenis=JenisDokumen.DAFTAR_DOKTER_AKTIF).count(), 1)

        ringkasan = services.ringkasan_final(lama)  # dihitung dari daftar final, bukan kolom baru
        self.assertEqual(ringkasan["dokter_umum"], 3)
        self.assertEqual(ringkasan["per_spesialisasi"]["MATA"], 1)
        self.assertEqual(services.evaluasi_sdm(lama.kredensial, aspek=lama).butir[0].nilai, 1)

        kosong = AspekSDM.objects.get(kredensial_id=self.pk["M002"])
        self.assertFalse(kosong.memakai_daftar_dokter)  # draft kosong -> alur baru, tidak ada data yang diubah
        self.assertEqual(len(katalog.FIELD_JUMLAH), 18)

    def test_migrasi_menerima_jenis_dokumen_baru_dan_constraint_unik_current(self):
        self.migrasi_maju()

        from django.db import IntegrityError, transaction

        from apps.documents.models import Dokumen, JenisDokumen

        buat = lambda **kw: Dokumen.objects.create(  # noqa: E731
            kredensial_id=self.pk["M001"], jenis=JenisDokumen.REKAP_SIP_DOKTER, file="rekap_sip_dokter/x.pdf",
            nama_file_asli="rekap.pdf", tipe_file="PDF", ukuran_byte=1, sha256="1" * 64, **kw,
        )  # fmt: skip
        buat(is_current=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            buat(is_current=True)  # satu Rekap SIP current per kredensial
        buat(is_current=False)  # histori boleh banyak
        with self.assertRaises(IntegrityError), transaction.atomic():
            Dokumen.objects.create(
                kredensial_id=self.pk["M001"], jenis="JENIS_TIDAK_DIKENAL", file="x/x.pdf", nama_file_asli="x.pdf",
                tipe_file="PDF", ukuran_byte=1, sha256="2" * 64,
            )  # fmt: skip
