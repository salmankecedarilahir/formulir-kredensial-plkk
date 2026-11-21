from copy import deepcopy
from unittest import skipUnless

from django.test import SimpleTestCase

from apps.export_pdf.models import ExportPDF
from apps.export_pdf.tests.base import TEMPLATE_ADA, ExportTestBase
from apps.monitoring.ekspor_snapshot import _satu
from apps.pratama import katalog


class SkemaSnapshotTests(SimpleTestCase):
    def test_rs_v1_lama_rekap_sip_lampiran_dan_pengesahan(self):
        awal = {"versi_snapshot": 1, "kredensial": {"id": 4}, "sdm": {"daftar_final_id": 9},
                "legalitas": {"jawaban": {"surat_izin_praktik": "YA"}}, "identitas_plkk": {"alamat": ""}}
        rekap = deepcopy(awal)
        rekap["sdm"].update(mode_input="JUMLAH", rekap_sip={"id": 12, "nama_file": "rekap.xlsx"},
                            dokter_umum={"jumlah": 12, "pilihan": "LEBIH_6", "nilai": 2})
        rekap["lampiran"] = {"dokumen": [{"dokumen_id": 12, "halaman_awal": 2}]}
        pengesahan = {**rekap, "pengesahan": {"tanggal_penilaian": "", "kepala_kantor": "Penguji"}}
        kini = {"pengajuan": {"id": "4", "nama": "RS Uji"}, "identitas_plkk": {"alamat": "", "kepala_kantor": "Penguji"},
                "aspek_sdm": {"daftar_final_id": 9, "jumlah_dokter_umum": 11}}
        for snapshot, beda in ((awal, False), (rekap, True), (pengesahan, True)):
            with self.subTest(keys=list(snapshot)):
                hasil = _satu(snapshot, kini)
                self.assertEqual(hasil["status"], "TERSEDIA")
                self.assertEqual(hasil["snapshot"], snapshot)
                self.assertIs(hasil["berbeda_dari_jawaban_sekarang"], beda)

    def test_pratama_menjaga_null_dan_integer_tanpa_membuka_subtree_asing(self):
        k = katalog.IDENTITAS[0]["kode"]
        j = katalog.LEGALITAS[0]["kode"]
        lama = {"jenis_formulir": "PRATAMA", "identitas": {k: None, "session_cookie": "sintetis"},
                "jawaban": {j: "YA"}, "nilai": {"total": 9007199254740993,
                                                 "bobot": {"a": 4, "storage_key": "internal"}}}
        hasil = _satu(lama, {"pratama": {"identitas": {k: None}, "jawaban": {j: "TIDAK"}}})
        self.assertTrue(hasil["berbeda_dari_jawaban_sekarang"])
        self.assertEqual(hasil["field_dikecualikan"], 2)
        self.assertEqual(hasil["snapshot"]["identitas"], {k: None})
        self.assertEqual(hasil["snapshot"]["nilai"], {"total": 9007199254740993, "bobot": {"a": 4}})
        self.assertEqual(lama["identitas"]["session_cookie"], "sintetis")

    def test_absen_versi_asing_dan_referensi_salah_dilaporkan(self):
        kini = {"pengajuan": {"id": "7"}}
        self.assertEqual(_satu({}, kini)["status"], "TIDAK_TERSEDIA")
        self.assertEqual(_satu({"versi_snapshot": 42}, kini)["status"], "SKEMA_TIDAK_DIKENAL")
        self.assertEqual(_satu({"versi_snapshot": 1, "kredensial": {"id": 9}}, kini)["status"], "REFERENSI_TIDAK_COCOK")


@skipUnless(TEMPLATE_ADA, "Template PDF RS resmi tidak tersedia.")
class ProdusenSnapshotRSTests(ExportTestBase):
    def test_snapshot_rs_yang_benar_benar_dibuat_lolos_allowlist(self):
        self.lengkapi()
        self.generate()
        pdf = ExportPDF.objects.get(kredensial=self.kredensial)
        hasil = _satu(pdf.snapshot, {"pengajuan": {"id": str(self.kredensial.pk), "nama": self.kredensial.nama_faskes_snapshot}})
        self.assertEqual(hasil["status"], "TERSEDIA", hasil)
        self.assertEqual(hasil["snapshot"], pdf.snapshot)


class RiwayatSnapshotDatabaseTests(ExportTestBase):
    def test_versi_hilang_asing_dan_terlalu_besar_selalu_parsial(self):
        from apps.monitoring.ekspor_snapshot import MAX_RIWAYAT, riwayat

        def pdf(versi, snapshot):
            return ExportPDF.objects.create(
                kredensial=self.kredensial, versi=versi, nilai_a=1, nilai_b=1, nilai_c=1,
                nilai_berbobot_a=4, nilai_berbobot_b=3, nilai_berbobot_c=2, total_nilai_akhir=9,
                persentase_exact="1/2", persentase_tampil="50%", kategori="C",
                nama_file="sintetis.pdf", ukuran_byte=1, jumlah_halaman=1, snapshot=snapshot)

        satu = pdf(1, {"versi_snapshot": 1, "kredensial": {"id": self.kredensial.pk}})
        kosong = pdf(2, {})
        asing = pdf(3, {"versi_snapshot": 99})
        besar = pdf(4, {"versi_snapshot": 1, "padding": "x" * (MAX_RIWAYAT + 100)})
        salah = pdf(5, {"versi_snapshot": 1, "kredensial": {"id": self.kredensial.pk + 1}})
        records = [{"id": p.pk, "versi": p.versi, "dibuat_pada": p.dibuat_pada, "sha256": p.sha256}
                   for p in (satu, kosong, asing, besar, salah)]
        result = riwayat(self.kredensial.export_pdf, records,
                         {"pengajuan": {"id": str(self.kredensial.pk), "nama": "Sintetis"}})
        self.assertEqual(result["status"], "PARSIAL")
        self.assertEqual([v["status"] for v in result["versi"]],
                         ["TERSEDIA", "TIDAK_TERSEDIA", "SKEMA_TIDAK_DIKENAL", "BATAS_RIWAYAT", "REFERENSI_TIDAK_COCOK"])
        self.assertNotIn("snapshot", result["versi"][3])
