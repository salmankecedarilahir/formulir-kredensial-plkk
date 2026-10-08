"""Aturan nilai Aspek Sarana dan Prasarana (fungsi murni: tanpa request, template, maupun database).

Hanya subtotal internal bagian Sarpras = "Nilai Aspek (b)":

    b = jumlah nilai pilihan terpilih pada semua butir katalog (apps/sarpras/katalog.py)

Pembobotan (b x 3), total nilai akhir, persentase (/319), dan kategori kredensial BUKAN bagian
modul ini. Nilai pilihan SELALU diambil dari katalog berdasarkan kode jawaban; nilai yang
dikirim dari luar (mis. browser) tidak pernah dipakai.

Status butir:
    FINAL          pilihan sah dengan nilai dari formulir
    BELUM_LENGKAP  belum dijawab
    NEEDS_REVIEW   pilihan yang aturan nilainya belum dikonfirmasi (Pilihan.nilai None). Formulir
                   saat ini tidak memiliki pilihan seperti itu; jalur ini menjaga agar aturan
                   yang belum pasti tidak pernah dihitung sebagai nilai final.
Nilai b hanya FINAL bila semua butir FINAL; selain itu hanya subtotal sementara (informasi).
"""

from dataclasses import dataclass, field

from .sdm import LABEL_STATUS, STATUS_BELUM_LENGKAP, STATUS_FINAL, STATUS_PERLU_KONFIRMASI, NilaiButir

__all__ = [
    "LABEL_STATUS",
    "STATUS_BELUM_LENGKAP",
    "STATUS_FINAL",
    "STATUS_PERLU_KONFIRMASI",
    "HasilKelompok",
    "HasilNilaiSarpras",
    "JawabanTidakDikenal",
    "hitung_nilai_aspek_sarpras",
    "nilai_butir",
]


class JawabanTidakDikenal(ValueError):
    """Kode jawaban bukan pilihan butir tersebut (harus sudah ditolak validasi sebelum dinilai)."""


@dataclass(frozen=True)
class HasilKelompok:
    kode: str
    label: str
    butir: tuple
    nilai_maks: int
    status: str
    nilai: int | None  # hanya terisi bila semua butir kelompok FINAL
    subtotal_sementara: int


@dataclass(frozen=True)
class HasilNilaiSarpras:
    butir: tuple
    kelompok: tuple
    status: str
    nilai_aspek: int | None  # hanya terisi bila status FINAL
    subtotal_sementara: int  # jumlah nilai butir yang sudah final; INFORMASI, bukan nilai final
    nilai_maks: int
    pesan: tuple = field(default_factory=tuple)

    @property
    def final(self):
        return self.status == STATUS_FINAL


def _status_gabungan(butir):
    if any(b.status == STATUS_PERLU_KONFIRMASI for b in butir):
        return STATUS_PERLU_KONFIRMASI
    if any(b.status == STATUS_BELUM_LENGKAP for b in butir):
        return STATUS_BELUM_LENGKAP
    return STATUS_FINAL


def nilai_butir(butir, jawaban, belum_dijawab):
    """NilaiButir untuk satu butir katalog. Kode jawaban di luar pilihan butir -> JawabanTidakDikenal."""
    if jawaban in (None, "", belum_dijawab):
        return NilaiButir(butir.kode, butir.label, None, STATUS_BELUM_LENGKAP, "Belum dijawab")
    pilihan = butir.ambil_pilihan(jawaban)
    if pilihan is None:
        raise JawabanTidakDikenal(f"Jawaban {jawaban!r} bukan pilihan butir {butir.kode}.")
    if pilihan.nilai is None:
        return NilaiButir(
            butir.kode, butir.label, None, STATUS_PERLU_KONFIRMASI, f"Perlu konfirmasi aturan nilai: {butir.label} - {pilihan.label}"
        )
    return NilaiButir(butir.kode, butir.label, pilihan.nilai, STATUS_FINAL, pilihan.label)


def hitung_nilai_aspek_sarpras(*, kelompok, jawaban, belum_dijawab):
    """Hitung Nilai Aspek Sarpras (b).

    - kelompok: urutan katalog Kelompok (apps.sarpras.katalog.KELOMPOK)
    - jawaban: {kode butir: kode pilihan}; butir yang tidak ada dianggap belum dijawab
    - belum_dijawab: kode "belum dijawab" pada katalog
    """
    semua = []
    hasil_kelompok = []
    for k in kelompok:
        butir = tuple(nilai_butir(b, jawaban.get(b.kode), belum_dijawab) for b in k.butir)
        semua.extend(butir)
        status = _status_gabungan(butir)
        subtotal = sum(b.nilai for b in butir if b.final)
        hasil_kelompok.append(
            HasilKelompok(
                kode=k.kode,
                label=k.label,
                butir=butir,
                nilai_maks=k.nilai_maks,
                status=status,
                nilai=subtotal if status == STATUS_FINAL else None,
                subtotal_sementara=subtotal,
            )
        )

    status = _status_gabungan(semua)
    subtotal = sum(b.nilai for b in semua if b.final)
    pesan = [b.keterangan for b in semua if b.status == STATUS_PERLU_KONFIRMASI]
    belum = sum(b.status == STATUS_BELUM_LENGKAP for b in semua)
    if belum:
        pesan.append(f"{belum} butir belum dijawab.")
    return HasilNilaiSarpras(
        butir=tuple(semua),
        kelompok=tuple(hasil_kelompok),
        status=status,
        nilai_aspek=subtotal if status == STATUS_FINAL else None,
        subtotal_sementara=subtotal,
        nilai_maks=sum(k.nilai_maks for k in hasil_kelompok),
        pesan=tuple(pesan),
    )
