"""Test import dengan dataset asli DKI Jakarta (bila file tersedia di data/raw/).

File asli tidak masuk Git, sehingga test ini otomatis dilewati di clone baru.
Parsing file (~665 MB XML) memakan waktu beberapa menit; untuk menjalankan
test cepat tanpanya: `python manage.py test --exclude-tag dataset_asli`.
Hanya kolom wilayah/kode/nama faskes yang dibaca; data pribadi tidak disentuh.
"""

import hashlib
from unittest import skipUnless

from django.conf import settings
from django.db.models import Count
from django.test import TestCase, tag

from apps.faskes import importers
from apps.faskes.models import Faskes, Wilayah

KANDIDAT_PATH = [
    settings.BASE_DIR / "data" / "raw" / "DKI_JAKARTA.xlsx",
    settings.BASE_DIR / "data" / "raw" / "DKI JAKARTA.xlsx",
]
DATASET_ASLI = next((p for p in KANDIDAT_PATH if p.is_file()), None)

# Versi file yang dianalisis pada Tahap 1.5. Angka pasti hanya diuji untuk versi ini.
SHA256_DATASET_DIANALISIS = "7d71a8f6c965e24c971938baa0ccdf8a05897858287964fee77bb7a254e2da93"


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@tag("dataset_asli")
@skipUnless(DATASET_ASLI, "dataset asli DKI Jakarta tidak tersedia di data/raw/")
class DatasetAsliTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hash_sebelum = sha256_file(DATASET_ASLI)
        mapping = importers.KolomMapping(
            kode=importers.DEFAULT_KOLOM_KODE,
            nama=importers.DEFAULT_KOLOM_NAMA,
            wilayah=importers.DEFAULT_KOLOM_WILAYAH,
        )
        cls.ekstraksi = importers.baca_faskes(DATASET_ASLI, mapping)
        cls.dedup = importers.deduplikasi(cls.ekstraksi.records)
        cls.hash_sesudah = sha256_file(DATASET_ASLI)

    def test_file_sumber_tidak_berubah(self):
        self.assertEqual(self.hash_sesudah, self.hash_sebelum)

    def test_kualitas_data_master_faskes(self):
        self.assertEqual(self.ekstraksi.baris_header, 1)
        self.assertEqual(self.ekstraksi.kode_numerik, 0)
        self.assertEqual(self.dedup.konflik, {})
        self.assertEqual({r.wilayah for r in self.dedup.unik}, {"DKI JAKARTA"})

    def test_angka_sesuai_analisis(self):
        if self.hash_sebelum != SHA256_DATASET_DIANALISIS:
            self.skipTest("dataset berbeda dari versi yang dianalisis")
        self.assertEqual(self.ekstraksi.sheet, "Sheet")
        self.assertEqual(self.ekstraksi.jumlah_baris, 122_177)
        # Satu-satunya baris kode 1500000001453 bernama "NULL" -> dilewati, tidak ditebak.
        self.assertEqual(self.ekstraksi.tidak_valid, [(35_859, "nama kosong")])
        self.assertEqual(len(self.ekstraksi.records), 122_176)
        self.assertEqual(self.dedup.jumlah_duplikat, 121_987)
        self.assertEqual(len(self.dedup.unik), 189)
        self.assertEqual(len(self.dedup.nama_banyak_kode), 5)

    def test_import_dua_kali_tidak_menduplikasi(self):
        jumlah = len(self.dedup.unik)

        pertama = importers.simpan_faskes(self.dedup.unik)
        kedua = importers.simpan_faskes(self.dedup.unik)

        self.assertEqual((pertama.wilayah_baru, pertama.faskes_baru), (1, jumlah))
        self.assertEqual((kedua.wilayah_baru, kedua.faskes_baru, kedua.faskes_tetap), (0, 0, jumlah))
        self.assertEqual(list(Wilayah.objects.values_list("nama", flat=True)), ["DKI JAKARTA"])
        self.assertEqual(Faskes.objects.count(), jumlah)
        self.assertFalse(Faskes.objects.filter(kode_faskes="").exists())
        self.assertFalse(Faskes.objects.filter(nama_faskes="").exists())
        self.assertFalse(
            Faskes.objects.values("wilayah", "kode_faskes").annotate(n=Count("pk")).filter(n__gt=1).exists()
        )
        self.assertTrue(all(isinstance(k, str) for k in Faskes.objects.values_list("kode_faskes", flat=True)))
