"""Aturan nilai Aspek Lainnya (fungsi murni: tanpa request, template, maupun database).

Hanya subtotal internal bagian D = "Nilai Aspek (c)":

    c = jumlah nilai pilihan terpilih pada semua butir katalog (apps/aspek_lainnya/katalog.py)

Pembobotan (c x 2), total nilai akhir, persentase (/319), dan kategori kredensial BUKAN bagian
modul ini. Nilai pilihan SELALU diambil dari katalog berdasarkan kode jawaban; nilai yang
dikirim dari luar (mis. browser) tidak pernah dipakai.

Status butir sama dengan Sarpras (`nilai_butir` dipakai bersama):
    FINAL          pilihan sah dengan nilai dari formulir
    BELUM_LENGKAP  belum dijawab (BUKAN nilai 0)
    NEEDS_REVIEW   pilihan yang aturan nilainya belum dikonfirmasi (Pilihan.nilai None). Formulir
                   saat ini tidak memiliki pilihan seperti itu.
Nilai c hanya FINAL bila semua butir FINAL; selain itu hanya subtotal sementara (informasi).
"""

from dataclasses import dataclass, field

from .sarpras import (
    LABEL_STATUS,
    STATUS_BELUM_LENGKAP,
    STATUS_FINAL,
    STATUS_PERLU_KONFIRMASI,
    JawabanTidakDikenal,
    nilai_butir,
)

__all__ = [
    "LABEL_STATUS",
    "STATUS_BELUM_LENGKAP",
    "STATUS_FINAL",
    "STATUS_PERLU_KONFIRMASI",
    "HasilNilaiAspekLainnya",
    "JawabanTidakDikenal",
    "hitung_nilai_aspek_lainnya",
]


@dataclass(frozen=True)
class HasilNilaiAspekLainnya:
    butir: tuple
    status: str
    nilai_aspek: int | None  # hanya terisi bila status FINAL
    subtotal_sementara: int  # jumlah nilai butir yang sudah final; INFORMASI, bukan nilai final
    nilai_maks: int
    pesan: tuple = field(default_factory=tuple)

    @property
    def final(self):
        return self.status == STATUS_FINAL


def hitung_nilai_aspek_lainnya(*, butir, jawaban, belum_dijawab):
    """Hitung Nilai Aspek Lainnya (c).

    - butir: urutan katalog Butir (apps.aspek_lainnya.katalog.SEMUA_BUTIR)
    - jawaban: {kode butir: kode pilihan}; butir yang tidak ada dianggap belum dijawab
    - belum_dijawab: kode "belum dijawab" pada katalog
    Kode jawaban di luar pilihan butir -> JawabanTidakDikenal (harus sudah ditolak validasi).
    """
    hasil = tuple(nilai_butir(b, jawaban.get(b.kode), belum_dijawab) for b in butir)
    if any(b.status == STATUS_PERLU_KONFIRMASI for b in hasil):
        status = STATUS_PERLU_KONFIRMASI
    elif any(b.status == STATUS_BELUM_LENGKAP for b in hasil):
        status = STATUS_BELUM_LENGKAP
    else:
        status = STATUS_FINAL

    subtotal = sum(b.nilai for b in hasil if b.final)
    pesan = [b.keterangan for b in hasil if b.status == STATUS_PERLU_KONFIRMASI]
    belum = sum(b.status == STATUS_BELUM_LENGKAP for b in hasil)
    if belum:
        pesan.append(f"{belum} butir belum dijawab.")
    return HasilNilaiAspekLainnya(
        butir=hasil,
        status=status,
        nilai_aspek=subtotal if status == STATUS_FINAL else None,
        subtotal_sementara=subtotal,
        nilai_maks=sum(b.nilai_maks for b in butir),
        pesan=tuple(pesan),
    )
