from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from apps.faskes.models import Faskes, Wilayah, nama_faskes_ganda


class WilayahFaskesModelTests(TestCase):
    def test_nama_wilayah_unik_tanpa_membedakan_huruf_besar_kecil(self):
        Wilayah.objects.create(nama="DKI JAKARTA")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Wilayah.objects.create(nama="dki jakarta")

    def test_kode_faskes_unik_per_wilayah(self):
        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        Faskes.objects.create(wilayah=wilayah, kode_faskes="K001", nama_faskes="RS A")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Faskes.objects.create(wilayah=wilayah, kode_faskes="K001", nama_faskes="RS B")

    def test_kode_unik_secara_nasional(self):
        """Master terbaru: KODE PLKK unik di seluruh 11 Kanwil, sehingga kode sama di wilayah lain ditolak."""
        jakarta = Wilayah.objects.create(nama="DKI JAKARTA")
        jabar = Wilayah.objects.create(nama="JAWA BARAT")
        Faskes.objects.create(wilayah=jakarta, kode_faskes="K001", nama_faskes="RS A")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Faskes.objects.create(wilayah=jabar, kode_faskes="K001", nama_faskes="RS B")
        self.assertEqual(Faskes.objects.filter(kode_faskes="K001").count(), 1)

    def test_kode_disimpan_sebagai_teks_apa_adanya(self):
        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        Faskes.objects.create(wilayah=wilayah, kode_faskes="0101", nama_faskes="RS A")
        self.assertEqual(Faskes.objects.get().kode_faskes, "0101")

    def test_label_pilihan_menambahkan_kode_untuk_nama_ganda(self):
        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        a = Faskes.objects.create(wilayah=wilayah, kode_faskes="3204", nama_faskes="RS TEBET")
        b = Faskes.objects.create(wilayah=wilayah, kode_faskes="7113", nama_faskes="rs tebet")
        c = Faskes.objects.create(wilayah=wilayah, kode_faskes="7780", nama_faskes="RS ANTAM MEDIKA")

        ganda = nama_faskes_ganda(Faskes.objects.filter(wilayah=wilayah))

        self.assertEqual(ganda, {"rs tebet"})
        self.assertEqual(
            [a.label_pilihan(ganda), b.label_pilihan(ganda), c.label_pilihan(ganda)],
            ["RS TEBET (3204)", "rs tebet (7113)", "RS ANTAM MEDIKA"],
        )

    def test_wilayah_baru_dapat_ditambahkan_tanpa_perubahan_skema(self):
        jakarta = Wilayah.objects.create(nama="DKI JAKARTA")
        jabar = Wilayah.objects.create(nama="JAWA BARAT")
        Faskes.objects.create(wilayah=jakarta, kode_faskes="K001", nama_faskes="RS A")
        Faskes.objects.create(wilayah=jabar, kode_faskes="K002", nama_faskes="RS B")
        self.assertEqual(jabar.faskes.get().nama_faskes, "RS B")

    def test_wilayah_yang_memiliki_faskes_tidak_dapat_dihapus(self):
        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        Faskes.objects.create(wilayah=wilayah, kode_faskes="K001", nama_faskes="RS A")
        with self.assertRaises(ProtectedError):
            wilayah.delete()
