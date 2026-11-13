"""laporan_pemilik_browser: hanya jumlah, baca-saja, tidak membocorkan identitas pemilik/kredensial."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.kredensial import pemilik
from apps.kredensial.models import Kredensial

from .base import DataUjiMixin


class LaporanPemilikBrowserTests(DataUjiMixin, TestCase):
    def laporan(self):
        keluar = StringIO()
        call_command("laporan_pemilik_browser", stdout=keluar)
        return keluar.getvalue()

    def test_menghitung_terikat_dan_tanpa_pemilik_tanpa_mengubah_data(self):
        k1 = self.buat_kredensial(periode=2026)
        k2 = self.buat_kredensial(self.buat_faskes("K002", "RS Beta"), periode=2026)
        k3 = self.buat_kredensial(self.buat_faskes("K003", "RS Gamma"), periode=2026)
        token_a, token_b = "A" * 43, "B" * 43
        Kredensial.objects.filter(pk=k1.pk).update(pemilik_browser=pemilik.hash_token(token_a))
        Kredensial.objects.filter(pk=k2.pk).update(pemilik_browser=pemilik.hash_token(token_b))
        sebelum = list(Kredensial.objects.order_by("pk").values_list("pk", "pemilik_browser", "status"))

        teks = self.laporan()
        self.assertIn("Total kredensial                         : 3", teks)
        self.assertIn("Terikat pada cookie browser              : 2 (dari 2 browser berbeda)", teks)
        self.assertIn("Tanpa pemilik (dibuat sebelum fitur ini) : 1", teks)
        self.assertEqual(list(Kredensial.objects.order_by("pk").values_list("pk", "pemilik_browser", "status")), sebelum)  # baca-saja
        self.assertEqual(k3.pk, Kredensial.objects.get(pemilik_browser__isnull=True).pk)

    def test_tidak_mencetak_identitas(self):
        k = self.buat_kredensial(periode=2026)
        hash_pemilik = pemilik.hash_token("C" * 43)
        Kredensial.objects.filter(pk=k.pk).update(pemilik_browser=hash_pemilik)
        teks = self.laporan()
        for rahasia in (hash_pemilik, "C" * 43, "RS Alfa", "K001"):
            self.assertNotIn(rahasia, teks)

    def test_database_kosong(self):
        teks = self.laporan()
        self.assertIn("Total kredensial                         : 0", teks)
