"""Daftar langkah (progress step) alur kredensial.

Sejak Tahap 7 keenam langkah tersedia: "Identitas", "Legalitas", "SDM", "Sarana & Prasarana",
"Aspek Lainnya", dan "Review". Langkah Review "Siap dinilai" hanya bila seluruh prasyarat nilai
kredensial terpenuhi (apps/kredensial/review.py).
"""

from dataclasses import dataclass

from apps.aspek_lainnya.services import aspek_lainnya_lengkap
from apps.sarpras.services import sarpras_lengkap
from apps.sdm.services import sdm_lengkap

from .legalitas import legalitas_lengkap
from .review import nilai_kredensial_final

KETERANGAN_REVIEW = {True: "Siap dinilai", False: "Belum siap dinilai"}


@dataclass(frozen=True)
class Langkah:
    kode: str
    label: str
    url_name: str | None = None  # None = belum tersedia


LANGKAH = (
    Langkah("identitas", "Identitas", "kredensial:identitas"),
    Langkah("legalitas", "Legalitas", "kredensial:legalitas"),
    Langkah("sdm", "SDM", "sdm:sdm"),
    Langkah("sarana", "Sarana & Prasarana", "sarpras:sarpras"),
    Langkah("lainnya", "Aspek Lainnya", "aspek_lainnya:aspek_lainnya"),
    Langkah("review", "Review", "kredensial:review"),
)


def _selesai(kredensial, kode):
    if kode == "identitas":
        return kredensial.identitas_lengkap
    if kode == "legalitas":
        # Dihitung terhadap hari ini: izin yang kemarin berlaku dapat menjadi kedaluwarsa.
        return legalitas_lengkap(kredensial)
    if kode == "sdm":
        # Daftar dokter FINAL + semua pilihan manual + Nilai Aspek (a) dapat difinalisasi.
        return sdm_lengkap(kredensial)
    if kode == "sarana":
        # Semua butir Sarpras terjawab + Nilai Aspek (b) dapat difinalisasi.
        return sarpras_lengkap(kredensial)
    if kode == "lainnya":
        # Semua butir Aspek Lainnya terjawab + Nilai Aspek (c) dapat difinalisasi.
        return aspek_lainnya_lengkap(kredensial)
    if kode == "review":
        # Seluruh prasyarat nilai kredensial terpenuhi (termasuk nilai a/b/c sudah dicatat).
        return nilai_kredensial_final(kredensial)
    return False


def susun_langkah(kredensial, aktif=None, *, review=None):
    """Data tampilan stepper untuk satu kredensial.

    `aktif` adalah kode langkah pada halaman yang sedang dibuka (atau None
    untuk halaman ringkasan). `review` = hasil review.susun_review yang sudah dihitung
    halaman Review (agar tidak dihitung dua kali).
    """
    hasil = []
    for nomor, langkah in enumerate(LANGKAH, start=1):
        tersedia = langkah.url_name is not None
        if langkah.kode == "review":
            # Review hanya dapat siap bila kelima langkah pengisian lengkap (hemat perhitungan).
            if review is not None:
                selesai = review.hasil.is_final
            else:
                selesai = tersedia and all(l["selesai"] for l in hasil) and _selesai(kredensial, langkah.kode)
        else:
            selesai = tersedia and _selesai(kredensial, langkah.kode)
        if not tersedia:
            keterangan = "Belum tersedia"
        elif langkah.kode == "review":
            keterangan = KETERANGAN_REVIEW[selesai]
        else:
            keterangan = "Lengkap" if selesai else "Belum lengkap"
        hasil.append(
            {
                "nomor": nomor,
                "kode": langkah.kode,
                "label": langkah.label,
                "tersedia": tersedia,
                "aktif": langkah.kode == aktif,
                "selesai": selesai,
                "keterangan": keterangan,
                "url_name": langkah.url_name,
            }
        )
    return hasil
