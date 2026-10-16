from django.contrib.auth import get_user_model

from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial import services


class DataUjiMixin:
    """Admin + satu wilayah + satu kantor cabang + satu faskes. Semua data di test ini fiktif."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user("admin", password="x", is_staff=True)
        cls.jakarta = Wilayah.objects.create(nama="DKI JAKARTA")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.jakarta, nama="JAKARTA UJI")
        cls.faskes = Faskes.objects.create(wilayah=cls.jakarta, kantor=cls.kantor, kode_faskes="K001", nama_faskes="RS Alfa")

    def buat_faskes(self, kode, nama, wilayah=None, kantor=None, **kwargs):
        """Faskes uji; tanpa `kantor` dipakai kantor uji pada wilayah itu (dibuat bila belum ada)."""
        wilayah = wilayah or self.jakarta
        if kantor is None:
            kantor = self.kantor if wilayah == self.jakarta else KantorCabang.objects.get_or_create(wilayah=wilayah, nama="KANTOR UJI")[0]
        return Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes=kode, nama_faskes=nama, **kwargs)

    def buat_kredensial(self, faskes=None, periode=2026):
        """Kredensial lewat service (lengkap dengan baris identitas kosong)."""
        return services.buat_kredensial(faskes=faskes or self.faskes, periode=periode, dibuat_oleh=self.admin)


# Isian identitas lengkap (fiktif) sebagaimana dikirim browser: nama field memakai prefix form.
IDENTITAS_LENGKAP = {
    "plkk-alamat": "Jl. Contoh No. 1\nJakarta",
    "plkk-kode_pos": "01234",
    "plkk-nomor_telepon": "(021) 555-0100",
    "plkk-email": "rs@example.test",
    "plkk-npwp": "01.234.567.8-901.000",
    "plkk-jenis": "RUMAH_SAKIT_UMUM",
    "plkk-status_kepemilikan": "SWASTA",
    "plkk-nama_dokter_penanggung_jawab": "dr. Contoh Satu",
    "plkk-nomor_telepon_dokter_penanggung_jawab": "0812-0000-0001",
    "pemilik-nama_pemilik_pimpinan": "Pimpinan Contoh",
    "pemilik-nomor_telepon": "081200000002",
    "pemilik-email": "pemilik@example.test",
}
