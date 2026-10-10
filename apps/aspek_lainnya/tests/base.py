"""Fixture SINTETIS untuk test Aspek Lainnya (semua data fiktif)."""

from django.test import TestCase
from django.urls import reverse

from apps.aspek_lainnya import katalog, services
from apps.kredensial.tests.base import DataUjiMixin

BELUM = katalog.BELUM_DIJAWAB

# Isi bagian "D. ASPEK LAINNYA" formulir resmi, disalin MANUAL dari PDF (halaman 4), tidak dibangun
# dari katalog: [(nomor, label persis PDF, [(pilihan, nilai), ...]), ...].
ISI_PDF = [
    (1, "Standar pelayanan", [("Tidak", 0), ("Ya", 2)]),
    (2, "Prosedur administrasi dan pelaporan", [("Tidak", 0), ("Ya", 2)]),
    (3, "Kesediaan menggunakan aplikasi PLKK", [("Tidak", 0), ("Ya", 2)]),
    (4, "Kesediaan memasang logo PLKK dan media informasi", [("Tidak", 0), ("Ya", 2)]),
]


def jawaban(pilih=None, **ubah):
    """{kode butir: kode pilihan}. `pilih(butir)` memilih pilihan per butir; default semua belum dijawab."""
    data = {b.kode: (pilih(b).kode if pilih else BELUM) for b in katalog.SEMUA_BUTIR}
    data.update(ubah)
    return data


def jawaban_maks(**ubah):
    return jawaban(lambda b: max(b.pilihan, key=lambda p: p.nilai), **ubah)


def jawaban_min(**ubah):
    return jawaban(lambda b: min(b.pilihan, key=lambda p: p.nilai), **ubah)


class AspekLainnyaTestMixin(DataUjiMixin):
    def setUp(self):
        super().setUp()
        self.kredensial = self.buat_kredensial()
        self.url = reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk])
        self.url_detail = reverse("kredensial:detail", args=[self.kredensial.pk])

    def aspek(self, kredensial=None):
        return services.aspek_lainnya(kredensial or self.kredensial)

    def kirim(self, aksi, data=None, url=None, **kwargs):
        """POST seperti browser: butir BELUM_DIJAWAB tidak dikirim (radio tidak dipilih)."""
        post = {f"lainnya-{k}": v for k, v in (data or {}).items() if v != BELUM}
        return self.client.post(url or self.url, {"aksi": aksi, **post}, **kwargs)


class AspekLainnyaTestCase(AspekLainnyaTestMixin, TestCase):
    pass
