"""Deteksi kemungkinan duplikat kandidat dokter (fungsi murni; tidak pernah menggabungkan otomatis).

OCR beberapa halaman/file dapat membaca dokter yang sama lebih dari sekali. Pasangan yang
dicurigai hanya DITAMPILKAN sebagai "Kemungkinan duplikat"; admin memilih Gabungkan atau
Tetap pisah. Tingkat kemiripan (konservatif):

  SAMA           nama identik setelah normalisasi ringan (huruf besar/kecil, spasi, tanda baca),
                 termasuk gelar yang sama
  GELAR_BERBEDA  nama tanpa gelar identik, gelar berbeda (mis. "dr. A" dan "dr. A, Sp.PD")
  MIRIP          nama tanpa gelar sangat mirip (rasio >= 0,9; kemungkinan salah baca OCR)
"""

import difflib
import re
import unicodedata
from dataclasses import dataclass

from apps.ocr.parser_daftar_dokter import RE_GELAR_DR, RE_GELAR_SP

SAMA = "SAMA"
GELAR_BERBEDA = "GELAR_BERBEDA"
MIRIP = "MIRIP"

KETERANGAN = {
    SAMA: "Nama sama (huruf besar/kecil, spasi, dan tanda baca diabaikan)",
    GELAR_BERBEDA: "Nama sama, gelar berbeda",
    MIRIP: "Nama sangat mirip (kemungkinan salah baca OCR)",
}
RASIO_MIRIP = 0.9
PANJANG_MIN_MIRIP = 8


@dataclass(frozen=True)
class DugaanDuplikat:
    a: object
    b: object
    jenis: str
    rasio: float = 1.0

    @property
    def keterangan(self):
        if self.jenis == MIRIP:
            return f"{KETERANGAN[MIRIP]}, kemiripan {self.rasio:.0%}"
        return KETERANGAN[self.jenis]


def normalisasi_nama(nama):
    """Normalisasi ringan: NFKC, huruf kecil, tanda baca -> spasi, spasi dirapikan."""
    nama = unicodedata.normalize("NFKC", nama or "").casefold()
    nama = re.sub(r"[.,;:'\"`()\[\]/\\\-_|]+", " ", nama)
    return re.sub(r"\s+", " ", nama).strip()


def nama_tanpa_gelar(nama):
    """Nama tanpa gelar dr./drg./Sp.xx dan tanpa gelar di belakang koma (mis. ", M.Kes")."""
    nama = RE_GELAR_SP.sub(" ", nama or "")
    nama = RE_GELAR_DR.sub(" ", nama)
    nama = nama.split(",", 1)[0]
    return normalisasi_nama(nama)


def kunci_pasangan(a_pk, b_pk):
    return (a_pk, b_pk) if a_pk < b_pk else (b_pk, a_pk)


def deteksi_duplikat(kandidat, pasangan_tetap_pisah=frozenset()):
    """Daftar DugaanDuplikat antar `kandidat` (objek dengan .pk dan .nama).

    Pasangan yang sudah diputuskan "Tetap pisah" (kunci_pasangan) dilewati.
    """
    data = [(k, normalisasi_nama(k.nama), nama_tanpa_gelar(k.nama)) for k in kandidat]
    hasil = []
    for i, (a, norm_a, dasar_a) in enumerate(data):
        for b, norm_b, dasar_b in data[i + 1 :]:
            if kunci_pasangan(a.pk, b.pk) in pasangan_tetap_pisah:
                continue
            if norm_a and norm_a == norm_b:
                hasil.append(DugaanDuplikat(a, b, SAMA))
            elif dasar_a and dasar_a == dasar_b:
                hasil.append(DugaanDuplikat(a, b, GELAR_BERBEDA))
            elif min(len(dasar_a), len(dasar_b)) >= PANJANG_MIN_MIRIP:
                pembanding = difflib.SequenceMatcher(None, dasar_a, dasar_b)
                if pembanding.real_quick_ratio() >= RASIO_MIRIP and pembanding.quick_ratio() >= RASIO_MIRIP:
                    rasio = pembanding.ratio()
                    if rasio >= RASIO_MIRIP:
                        hasil.append(DugaanDuplikat(a, b, MIRIP, round(rasio, 3)))
    return hasil
