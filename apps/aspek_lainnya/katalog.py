"""Katalog Aspek Lainnya (bagian "D. ASPEK LAINNYA" formulir resmi).

SATU-SATUNYA sumber definisi butir, pilihan, dan nilai Aspek Lainnya. Modul Python murni (tanpa
Django ORM) agar dipakai model, form, aturan nilai (apps/scoring/aspek_lainnya.py), dan template
tanpa angka yang tersebar. Urutan butir dan pilihan = urutan pada PDF resmi
(templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf, halaman 4).

Bagian D tidak memiliki kelompok maupun baris judul tabel; setiap butir berpilihan "Tidak" (0) dan
"Ya" (2), sama polanya dengan bagian C: angka di samping pilihan adalah nilai pilihan tersebut.
Nilai Aspek (c) = jumlah nilai pilihan terpilih (maksimum 4 x 2 = 8).

Redaksi: `label` (UI) sama dengan `label_pdf` (teks persis formulir, spasi baris dirapikan); tidak
ditemukan salah ketik pada bagian D. Template PDF resmi tidak diubah.

Dataclass `Pilihan`/`Butir` dipakai bersama dengan katalog Sarpras (bentuknya identik) agar aturan
nilai per butir (`apps.scoring.sarpras.nilai_butir`) tidak diduplikasi.
"""

from apps.sarpras.katalog import Butir, Pilihan

BELUM_DIJAWAB = "BELUM_DIJAWAB"
LABEL_BELUM_DIJAWAB = "Belum dijawab"

TIDAK = "TIDAK"
YA = "YA"

__all__ = ["BELUM_DIJAWAB", "BUTIR", "ITEM", "NILAI_MAKS", "NILAI_MIN", "SEMUA_BUTIR", "Butir", "Pilihan"]


def _ya_tidak(kode, nomor, label, nilai_ya):
    """Butir dengan pilihan "Tidak" (0) lalu "Ya" (`nilai_ya`), urutan sesuai formulir."""
    return Butir(kode, nomor, label, (Pilihan(TIDAK, "Tidak", 0), Pilihan(YA, "Ya", nilai_ya)))


SEMUA_BUTIR = (
    _ya_tidak("standar_pelayanan", 1, "Standar pelayanan", 2),
    _ya_tidak("prosedur_administrasi_pelaporan", 2, "Prosedur administrasi dan pelaporan", 2),
    _ya_tidak("kesediaan_aplikasi_plkk", 3, "Kesediaan menggunakan aplikasi PLKK", 2),
    _ya_tidak("kesediaan_logo_media_informasi", 4, "Kesediaan memasang logo PLKK dan media informasi", 2),
)
ITEM = tuple(b.kode for b in SEMUA_BUTIR)
BUTIR = {b.kode: b for b in SEMUA_BUTIR}

# Maksimum Nilai Aspek (c) dihitung dari katalog (= 8 untuk formulir saat ini; diuji terhadap PDF).
NILAI_MAKS = sum(b.nilai_maks for b in SEMUA_BUTIR)
NILAI_MIN = sum(b.nilai_min for b in SEMUA_BUTIR)


def pilihan_field(kode):
    """Daftar (kode, label) pilihan sah satu butir untuk field model (termasuk BELUM_DIJAWAB)."""
    return [(BELUM_DIJAWAB, LABEL_BELUM_DIJAWAB), *((p.kode, p.label) for p in BUTIR[kode].pilihan)]


def nilai_sah(kode):
    """Semua nilai yang boleh tersimpan untuk butir `kode` (dipakai CHECK constraint & validasi)."""
    return [BELUM_DIJAWAB, *BUTIR[kode].kode_pilihan]
