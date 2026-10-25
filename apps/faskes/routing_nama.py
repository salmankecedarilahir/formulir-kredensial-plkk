"""Deteksi penanda jenis pada NAMA faskes, HANYA untuk routing formulir saat draft dibuat.

Hasilnya BUKAN klasifikasi resmi: tidak pernah ditulis ke `Faskes.jenis_faskes`, dan klasifikasi terverifikasi selalu
didahulukan (lihat `apps.faskes.klasifikasi.tentukan_routing`). Fungsi ini murni: tanpa database, tanpa pengaturan.

Pencocokan per KATA utuh (bukan potongan teks), setelah nama dinormalisasi (huruf besar, tanpa aksen, tanda baca menjadi
pemisah), sehingga "RS" di tengah kata biasa tidak cocok:

    RS, RSUD, "Rumah Sakit"                         -> RS
    KLINIK                                          -> KLINIK
    PUSKESMAS, "Pusat Kesehatan Masyarakat"         -> PUSKESMAS
    "Balai Pengobatan"                             -> BALAI_PENGOBATAN
    "Praktik Dokter Bersama"                        -> PRAKTIK_DOKTER_BERSAMA

Penanda yang didahului NON / BUKAN ("Non RS", "Bukan Rumah Sakit") berarti kebalikannya: dilaporkan sebagai NEGASI,
yang selalu diperlakukan sebagai kasus ambigu oleh pemanggil (tidak dirutekan diam-diam).

Tidak cocok (sengaja): POLIKLINIK, RSU/RSIA/RSAB (tidak ada pada aturan), "Praktik Dokter" tanpa "Bersama".
Nama tanpa penanda dirutekan ke RS sebagai default routing oleh pemanggil, bukan di sini.
"""

import re
import unicodedata

PENANDA_RS = "RS"
PENANDA_KLINIK = "KLINIK"
PENANDA_PUSKESMAS = "PUSKESMAS"
PENANDA_BALAI_PENGOBATAN = "BALAI_PENGOBATAN"
PENANDA_PRAKTIK_DOKTER_BERSAMA = "PRAKTIK_DOKTER_BERSAMA"
PENANDA_NEGASI = "NEGASI"
_KATA_NEGASI = frozenset({"NON", "BUKAN"})

_KATA = {
    "RS": PENANDA_RS,
    "RSUD": PENANDA_RS,
    "KLINIK": PENANDA_KLINIK,
    "PUSKESMAS": PENANDA_PUSKESMAS,
}
_FRASA = {
    ("RUMAH", "SAKIT"): PENANDA_RS,
    ("PUSAT", "KESEHATAN", "MASYARAKAT"): PENANDA_PUSKESMAS,
    ("BALAI", "PENGOBATAN"): PENANDA_BALAI_PENGOBATAN,
    ("PRAKTIK", "DOKTER", "BERSAMA"): PENANDA_PRAKTIK_DOKTER_BERSAMA,
}
_KATA_ALFANUMERIK = re.compile(r"[A-Z0-9]+")


def kata_nama(nama):
    """Kata-kata alfanumerik huruf besar tanpa aksen dari `nama` (tanda baca = pemisah)."""
    teks = unicodedata.normalize("NFKD", nama or "")
    teks = "".join(c for c in teks if not unicodedata.combining(c)).upper()
    return _KATA_ALFANUMERIK.findall(teks)


def deteksi_penanda(nama):
    """Himpunan penanda jenis faskes yang ditemukan pada nama. Kosong = tanpa penanda."""
    kata = kata_nama(nama)
    ditemukan = set()

    def catat(awal, penanda):
        negasi = awal > 0 and kata[awal - 1] in _KATA_NEGASI
        ditemukan.add(PENANDA_NEGASI if negasi else penanda)

    for i, k in enumerate(kata):
        if k in _KATA:
            catat(i, _KATA[k])
    for frasa, penanda in _FRASA.items():
        n = len(frasa)
        for i in range(len(kata) - n + 1):
            if tuple(kata[i : i + n]) == frasa:
                catat(i, penanda)
    return frozenset(ditemukan)
