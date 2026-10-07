"""Daftar langkah (progress step) alur kredensial.

Tahap 3: "Identitas" dan "Legalitas" aktif; langkah lain tampil tetapi
dinonaktifkan ("Belum tersedia") dan belum memiliki halaman.
"""

from dataclasses import dataclass

from .legalitas import legalitas_lengkap


@dataclass(frozen=True)
class Langkah:
    kode: str
    label: str
    url_name: str | None = None  # None = belum tersedia


LANGKAH = (
    Langkah("identitas", "Identitas", "kredensial:identitas"),
    Langkah("legalitas", "Legalitas", "kredensial:legalitas"),
    Langkah("sdm", "SDM"),
    Langkah("sarana", "Sarana & Prasarana"),
    Langkah("lainnya", "Aspek Lainnya"),
    Langkah("review", "Review"),
)


def _selesai(kredensial, kode):
    if kode == "identitas":
        return kredensial.identitas_lengkap
    if kode == "legalitas":
        # Dihitung terhadap hari ini: izin yang kemarin berlaku dapat menjadi kedaluwarsa.
        return legalitas_lengkap(kredensial)
    return False


def susun_langkah(kredensial, aktif=None):
    """Data tampilan stepper untuk satu kredensial.

    `aktif` adalah kode langkah pada halaman yang sedang dibuka (atau None
    untuk halaman ringkasan).
    """
    hasil = []
    for nomor, langkah in enumerate(LANGKAH, start=1):
        tersedia = langkah.url_name is not None
        selesai = tersedia and _selesai(kredensial, langkah.kode)
        if not tersedia:
            keterangan = "Belum tersedia"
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
