"""Daftar langkah (progress step) alur kredensial.

Pada Tahap 2 hanya "Identitas" yang aktif; langkah lain tampil tetapi
dinonaktifkan ("Belum tersedia") dan belum memiliki halaman.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Langkah:
    kode: str
    label: str
    url_name: str | None = None  # None = belum tersedia


LANGKAH = (
    Langkah("identitas", "Identitas", "kredensial:identitas"),
    Langkah("legalitas", "Legalitas"),
    Langkah("sdm", "SDM"),
    Langkah("sarana", "Sarana & Prasarana"),
    Langkah("lainnya", "Aspek Lainnya"),
    Langkah("review", "Review"),
)


def susun_langkah(kredensial, aktif=None):
    """Data tampilan stepper untuk satu kredensial.

    `aktif` adalah kode langkah pada halaman yang sedang dibuka (atau None
    untuk halaman ringkasan).
    """
    hasil = []
    for nomor, langkah in enumerate(LANGKAH, start=1):
        tersedia = langkah.url_name is not None
        if not tersedia:
            keterangan = "Belum tersedia"
        elif langkah.kode == "identitas":
            keterangan = "Lengkap" if kredensial.identitas_lengkap else "Belum lengkap"
        else:
            keterangan = ""
        hasil.append(
            {
                "nomor": nomor,
                "kode": langkah.kode,
                "label": langkah.label,
                "tersedia": tersedia,
                "aktif": langkah.kode == aktif,
                "keterangan": keterangan,
                "url_name": langkah.url_name,
            }
        )
    return hasil
