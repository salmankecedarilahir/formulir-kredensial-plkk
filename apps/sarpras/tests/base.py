"""Fixture SINTETIS untuk test Aspek Sarana dan Prasarana (semua data fiktif)."""

from django.test import TestCase
from django.urls import reverse

from apps.kredensial.tests.base import DataUjiMixin
from apps.sarpras import katalog, services

BELUM = katalog.BELUM_DIJAWAB

# Isi bagian "C. ASPEK SARANA DAN PRASARANA" formulir resmi, disalin MANUAL dari PDF (halaman 2-4),
# tidak dibangun dari katalog: (kelompok, [(nomor, label persis PDF, [(pilihan, nilai), ...]), ...]).
_T1 = [("Tidak", 0), ("Ya", 1)]
_T2 = [("Tidak", 0), ("Ya", 2)]
ISI_PDF = [
    (
        "Bangunan",
        [
            (1, "Kepemilikan", [("Sewa/Pinjam Pakai", 0), ("Milik", 1)]),
            (2, "Berada di jalan utama", _T1),
            (3, "Akses jalan", [("Satu arah", 0), ("Dua arah", 1)]),
            (4, "Dilewati kendaran umum", _T1),
            (
                5,
                "Tempat parkir",
                [
                    ("Tidak ada", 0),
                    ("Ada untuk kendaraan roda dua", 1),
                    ("Ada untuk kendaraan roda empat", 1),
                    ("Ada untuk kendaraan roda dua dan empat", 2),
                ],
            ),
            (6, "Sarana air bersih", _T1),
            (7, "Genset", _T2),
            (8, "Dokumen Surat Pernyataan Pengelolaan Lingkungan (SPPL)", _T1),
        ],
    ),
    (
        "Ruangan",
        [
            (1, "Ruang tunggu", _T1),
            (2, "Ruang pendaftaran", _T1),
            (3, "Ruang pemeriksaan", _T2),
            (4, "Ruang gawat darurat", _T2),
            (5, "Ruang rawat jalan", _T2),
            (6, "Ruang rawat inap", _T2),
            (7, "Ruang operasi", _T2),
            (8, "Ruang rawat intensif", _T2),
            (9, "Ruang radiologi", _T2),
            (10, "Ruang laboratorium", _T1),
            (11, "Ruang apotek/farmasi", _T1),
            (12, "Ruang rehabilitasi medik", _T2),
            (13, "Ruang pengelolaan limbah", _T1),
            (14, "Kamar jenazah", _T1),
            (15, "Ruang adminitrasi dan manajemen", _T1),
            (16, "Ruang rekam medis", _T1),
            (17, "Toilet pasien", _T1),
            (18, "Kantin", _T1),
            (19, "Ruang ibadah", _T1),
        ],
    ),
    (
        "Prasarana di ruang tunggu",
        [
            (1, "Dispenser/air mineral", _T1),
            (2, "Pendingin ruangan", _T1),
            (3, "Tempat sampah medis", _T1),
            (4, "Tempat sampah non-medis", _T1),
            (5, "Televisi", _T1),
            (6, "Koran dan/atau majalah", _T1),
            (7, "Sistem antrian", _T2),
            (8, "Sistem kepuasaan pelayanan", _T1),
            (9, "Jaringan internet (WIFI)", _T1),
        ],
    ),
    ("Prasarana lainnya", [(1, "Ambulans", _T2), (2, "Sistem Instalasi Gas medik", _T2), (3, "Alat Pemadam Api Ringan (APAR)", _T2)]),
    (
        "Layanan tambahan lainnya",
        [
            (1, "Perawatan di rumah (homecare)", _T2),
            (2, "Telemedicine", _T1),
            (3, "Sistem pendaftaran antrian daring (online)", _T1),
        ],
    ),
]


def jawaban(pilih=None, **ubah):
    """{kode butir: kode pilihan}. `pilih(butir)` memilih pilihan per butir; default semua belum dijawab."""
    data = {b.kode: (pilih(b).kode if pilih else BELUM) for b in katalog.SEMUA_BUTIR}
    data.update(ubah)
    return data


def _maks(butir):
    return max(butir.pilihan, key=lambda p: p.nilai)


def _min(butir):
    return min(butir.pilihan, key=lambda p: p.nilai)


def jawaban_maks(**ubah):
    return jawaban(_maks, **ubah)


def jawaban_min(**ubah):
    return jawaban(_min, **ubah)


class SarprasTestMixin(DataUjiMixin):
    def setUp(self):
        super().setUp()
        self.kredensial = self.buat_kredensial()
        self.url = reverse("sarpras:sarpras", args=[self.kredensial.pk])
        self.url_detail = reverse("kredensial:detail", args=[self.kredensial.pk])

    def aspek(self, kredensial=None):
        return services.aspek_sarpras(kredensial or self.kredensial)

    def kirim(self, aksi, data=None, url=None, **kwargs):
        """POST seperti browser: butir BELUM_DIJAWAB tidak dikirim (radio tidak dipilih)."""
        post = {f"sarpras-{k}": v for k, v in (data or {}).items() if v != BELUM}
        return self.client.post(url or self.url, {"aksi": aksi, **post}, **kwargs)


class SarprasTestCase(SarprasTestMixin, TestCase):
    pass
