"""Alamat klien untuk pembatas percobaan PIN: header yang dapat dipalsukan klien tidak boleh dipercaya di VPS.

Perilaku lama (Vercel: IP_KLIEN_HEADER kosong) tidak berubah; kasusnya sudah dicakup test_hapus_pin / test_hapus_konkurensi.
"""

from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.kredensial import pin

RF = RequestFactory()


def permintaan(remote="", **header):
    return RF.get("/", REMOTE_ADDR=remote, **header)


class AlamatKlienLamaTests(SimpleTestCase):
    @override_settings(IP_KLIEN_HEADER="")
    def test_default_lama_vercel(self):
        self.assertEqual(pin.alamat_klien(permintaan("10.0.0.1", HTTP_X_REAL_IP="198.51.100.7")), "198.51.100.7")
        self.assertEqual(pin.alamat_klien(permintaan("10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.9, 10.1.1.1")), "203.0.113.9")
        self.assertEqual(pin.alamat_klien(permintaan("10.0.0.1")), "10.0.0.1")


@override_settings(IP_KLIEN_HEADER="X-Real-IP")
class AlamatKlienVpsTests(SimpleTestCase):
    def test_header_yang_ditimpa_nginx_dipakai_dari_unix_socket(self):
        self.assertEqual(pin.alamat_klien(permintaan("", HTTP_X_REAL_IP="198.51.100.7")), "198.51.100.7")  # REMOTE_ADDR kosong = unix socket
        self.assertEqual(pin.alamat_klien(permintaan("127.0.0.1", HTTP_X_REAL_IP="198.51.100.7")), "198.51.100.7")

    def test_x_forwarded_for_dari_klien_diabaikan(self):
        palsu = permintaan("", HTTP_X_FORWARDED_FOR="1.2.3.4", HTTP_X_REAL_IP="198.51.100.7")
        self.assertEqual(pin.alamat_klien(palsu), "198.51.100.7")
        tanpa_real_ip = permintaan("", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(pin.alamat_klien(tanpa_real_ip), "tidak-diketahui")  # tidak jatuh ke X-Forwarded-For

    def test_sambungan_langsung_dari_luar_tidak_memercayai_header(self):
        langsung = permintaan("198.51.100.200", HTTP_X_REAL_IP="1.2.3.4", HTTP_X_FORWARDED_FOR="5.6.7.8")
        self.assertEqual(pin.alamat_klien(langsung), "198.51.100.200")  # alamat sambungan, bukan header palsu

    def test_pemalsuan_tidak_memecah_batas_per_klien(self):
        a = pin.kunci_klien(permintaan("", HTTP_X_REAL_IP="198.51.100.7", HTTP_X_FORWARDED_FOR="9.9.9.1"))
        b = pin.kunci_klien(permintaan("", HTTP_X_REAL_IP="198.51.100.7", HTTP_X_FORWARDED_FOR="9.9.9.2"))
        self.assertEqual(a, b)  # klien yang sama tidak bisa berganti "identitas" lewat X-Forwarded-For


@override_settings(IP_KLIEN_HEADER="REMOTE_ADDR")
class AlamatKlienTanpaProxyTests(SimpleTestCase):
    def test_header_tidak_pernah_dibaca(self):
        self.assertEqual(pin.alamat_klien(permintaan("127.0.0.1", HTTP_X_REAL_IP="1.2.3.4")), "127.0.0.1")
