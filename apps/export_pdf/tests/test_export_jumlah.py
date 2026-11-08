"""Export PDF resmi untuk credential BARU (SDM alur input jumlah + Rekap SIP Dokter).

Template dan mapping PDF TIDAK berubah: data SDM baru dipetakan ke kunci mapping yang sama dengan credential lama.
"""

from unittest import skipUnless

from django.urls import reverse

from apps.documents.tests.fixtures import unggah_bukti
from apps.export_pdf import mapping, snapshot
from apps.export_pdf.models import ExportPDF
from apps.sdm import katalog
from apps.sdm import services as sdm_services
from apps.sdm.models import AspekSDM
from apps.sdm.tests.base import jawaban_manual
from apps.sdm.tests.test_jumlah import JUMLAH_MAKS, JUMLAH_STANDAR, unggah_rekap

from .base import TEMPLATE_ADA, TOTAL_STANDAR, ExportTestBase, teks_area


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class ExportKredensialBaruTests(ExportTestBase):
    def lengkapi_baru(self, jumlah=None):
        self.isi_identitas()
        self.isi_legalitas()
        sdm_services.upload_rekap_sip(kredensial=self.segar(), berkas=unggah_rekap(), oleh=self.admin)
        unggah_bukti(self.segar(), oleh=self.admin)  # sertifikasi Ya wajib disertai file sertifikat (fiktif)
        sdm_services.simpan_aspek_sdm(
            self.segar(), jawaban_manual(), oleh=self.admin, lengkap=True, jumlah=JUMLAH_STANDAR if jumlah is None else jumlah
        )
        self.isi_sarpras()
        self.isi_lainnya()

    def test_export_berhasil_tanpa_verifikasi_daftar_dokter(self):
        self.lengkapi_baru()

        export = self.export()

        self.assertEqual(export.versi, 1)
        self.assertEqual(ExportPDF.objects.filter(kredensial=self.kredensial).count(), 1)
        self.assertFalse(AspekSDM.objects.get(kredensial=self.kredensial).memakai_daftar_dokter)

    def test_snapshot_sdm_baru_bentuk_sama_dengan_lama_plus_penanda(self):
        self.lengkapi_baru()
        snap = self.export().snapshot["sdm"]

        # Bentuk/nilai identik dengan credential lama berisi data yang sama (lihat test_export.test_isi_snapshot).
        self.assertEqual(snap["dokter_umum"], {"jumlah": 3, "nilai": 1, "pilihan": "1_5"})
        self.assertEqual(len(snap["spesialis"]), 17)
        self.assertEqual(snap["spesialis"]["PENYAKIT_DALAM"], {"jumlah": 2, "nilai": 1, "pilihan": "ADA"})
        self.assertEqual(snap["spesialis"]["BEDAH"], {"jumlah": 0, "nilai": 0, "pilihan": "TIDAK"})
        self.assertEqual(len(snap["manual"]), 14)
        self.assertEqual(snap["nilai_aspek"], 17)
        self.assertEqual(snap["jumlah_dokter"], {"dokter_umum": 3, "dokter_spesialis": 3, "dokter_lainnya": 0, "total": 6})
        # Penanda tambahan (aditif): credential lama = DAFTAR_DOKTER + daftar_final_id; baru = JUMLAH + metadata Rekap SIP.
        self.assertEqual(snap["mode_input"], "JUMLAH")
        self.assertIsNone(snap["daftar_final_id"])
        self.assertEqual(snap["rekap_sip"]["nama_file"], "rekap-sip.pdf")
        self.assertRegex(snap["rekap_sip"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertNotIn("teks_mentah", str(self.export().snapshot))  # tidak ada raw OCR di snapshot

    def test_nilai_dan_jumlah_dokter_tertulis_di_pdf_sama_dengan_lama(self):
        self.lengkapi_baru()
        export = self.export()
        data = self.path_file(export.file).read_bytes()

        def isi(kunci):
            item = mapping.MAPPING[kunci]
            return teks_area(data, item.halaman, item.kotak).strip()

        self.assertEqual((isi("nilai.a"), isi("nilai.b"), isi("nilai.c")), ("17", "57", "8"))
        self.assertEqual(isi("akhir.total_nilai_akhir"), str(TOTAL_STANDAR))
        self.assertEqual(isi("akhir.nilai_kredensial"), "79,94%")
        tanda = mapping.MAPPING["sdm.jumlah_dokter_umum"].opsi["1_5"]
        self.assertIn("jumlah dokter umum: 3", teks_area(data, 1, (300, tanda.y - 4, 412, tanda.y + 4)))

    def test_pdf_maks_319_kategori_a_angka_besar_dokter_umum(self):
        self.lengkapi_baru({**JUMLAH_MAKS, "jumlah_dokter_umum": 12_345})
        snap = self.export().snapshot

        self.assertEqual(snap["sdm"]["dokter_umum"], {"jumlah": 12345, "nilai": 2, "pilihan": "LEBIH_6"})
        self.assertEqual(snap["nilai"]["total"], 319)
        self.assertEqual(snap["nilai"]["maksimum"], 319)
        self.assertEqual(snap["nilai"]["kategori"], "A")
        isian = snapshot.isian(snap)
        self.assertEqual(isian["sdm.jumlah_dokter_umum"]["pilihan"], "LEBIH_6")
        self.assertEqual(isian["sdm.jumlah_dokter_umum"]["keterangan"], "(jumlah dokter umum: 12345)")
        self.assertEqual(isian["akhir.total_nilai_akhir"], "319")

    def test_semua_kunci_mapping_sdm_terisi_dari_snapshot_baru(self):
        self.lengkapi_baru()
        isian = snapshot.isian(self.export().snapshot)
        kunci_sdm = {k for k in mapping.MAPPING if k.startswith("sdm.")}
        self.assertEqual(kunci_sdm, {k for k in isian if k.startswith("sdm.")})
        self.assertEqual(
            {k for k in isian if k.startswith("sdm.spesialis.")},
            {f"sdm.spesialis.{kode}" for kode, _ in katalog.SPESIALISASI_RESMI},
        )

    def test_snapshot_lama_tanpa_penanda_baru_tetap_menghasilkan_isian(self):
        """Snapshot export yang dibuat sebelum perubahan ini (tanpa mode_input/rekap_sip) tetap terbaca."""
        self.lengkapi_baru()
        snap = self.export().snapshot
        lama = {**snap, "sdm": {k: v for k, v in snap["sdm"].items() if k not in ("mode_input", "rekap_sip")}}

        self.assertEqual(snapshot.isian(lama), snapshot.isian(snap))

    def test_unduh_pdf_dan_upload_pdf_bertanda_tangan_untuk_kredensial_baru(self):
        self.lengkapi_baru()
        self.export()

        response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, 1]))
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))

        response = self.upload_ttd(versi=1)
        self.assertEqual(response.status_code, 302)
        unduh = self.client.get(reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, 1, 1]))
        self.addCleanup(unduh.close)
        self.assertEqual(unduh.status_code, 200)
        self.assertEqual(unduh["Content-Type"], "application/pdf")

    def test_export_ditolak_bila_rekap_belum_diunggah(self):
        self.isi_identitas()
        self.isi_legalitas()
        # Jumlah tersimpan (draft) tetapi Rekap SIP belum ada dan nilai belum dicatat.
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=False, jumlah=JUMLAH_STANDAR)
        self.isi_sarpras()
        self.isi_lainnya()

        response = self.generate()

        self.assertEqual(ExportPDF.objects.count(), 0)
        self.assertEqual(response.status_code, 302)
