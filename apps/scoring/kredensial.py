"""Nilai kredensial keseluruhan (fungsi murni: tanpa request, template, maupun database).

Sumber: tabel penilaian akhir formulir resmi (templates/official/..., halaman 4):

    No   Nilai Aspek   Total Nilai   Bobot   Nilai Akhir
    (p)  (q)           (r)           (s)     (t) = (r) x (s)
    1    a             .             4       .
    2    b             .             3       .
    3    c             .             2       .
                       Total Nilai Akhir
    Nilai Kredensial = (Total Nilai Akhir/319) * 100%

    > 75%      A
    50% - 75%  B   (rentang inklusif: tepat 50% dan tepat 75% = B)
    < 50%      C

a = Nilai Aspek SDM (maks. 33), b = Nilai Aspek Sarana dan Prasarana (maks. 57),
c = Nilai Aspek Lainnya (maks. 8). 33 x 4 + 57 x 3 + 8 x 2 = 132 + 171 + 16 = 319.

Aspek Legalitas TIDAK memiliki bobot dan tidak masuk pembilang maupun pembagi 319: legalitas
adalah syarat (prasyarat), bukan komponen nilai. Prasyarat dicek oleh pemanggil
(apps/kredensial/review.py) dan diteruskan sebagai `alasan_belum_siap`.

Presisi: persentase disimpan sebagai `fractions.Fraction` (eksak, tanpa float biner).
Kategori SELALU ditentukan dari nilai eksak; nilai tampilan (2 desimal, dibulatkan) hanya
untuk dibaca dan tidak pernah dipakai menentukan kategori.
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

BOBOT_SDM = 4
BOBOT_SARPRAS = 3
BOBOT_LAINNYA = 2

NILAI_MAKS_A = 33
NILAI_MAKS_B = 57
NILAI_MAKS_C = 8

# Pembagi tetap menurut formulir. Tidak dihitung ulang dari data dan tidak memuat Legalitas.
NILAI_MAKSIMUM = 319
assert NILAI_MAKS_A * BOBOT_SDM + NILAI_MAKS_B * BOBOT_SARPRAS + NILAI_MAKS_C * BOBOT_LAINNYA == NILAI_MAKSIMUM

KATEGORI_A = "A"
KATEGORI_B = "B"
KATEGORI_C = "C"
BATAS_ATAS = Fraction(75)  # > 75% -> A; tepat 75% -> B
BATAS_BAWAH = Fraction(50)  # < 50% -> C; tepat 50% -> B

KRITERIA = (
    (KATEGORI_A, "> 75%"),
    (KATEGORI_B, "50% - 75%"),
    (KATEGORI_C, "< 50%"),
)

_DUA_DESIMAL = Decimal("0.01")


def _eksak(persentase):
    """Persentase sebagai Fraction eksak. float ditolak: float biner tidak boleh menentukan kategori."""
    if isinstance(persentase, bool) or isinstance(persentase, float):
        raise TypeError("Persentase harus int, Decimal, atau Fraction (bukan float/bool).")
    if isinstance(persentase, Decimal):
        if not persentase.is_finite():
            raise ValueError("Persentase harus bilangan berhingga.")
        return Fraction(persentase)
    if isinstance(persentase, (int, Fraction)):
        return Fraction(persentase)
    raise TypeError(f"Tipe persentase tidak didukung: {type(persentase).__name__}.")


def kategori_kredensial(persentase):
    """Kategori A/B/C dari persentase EKSAK (int, Decimal, atau Fraction).

    > 75 -> A; 50 <= p <= 75 -> B; < 50 -> C.
    """
    p = _eksak(persentase)
    if p > BATAS_ATAS:
        return KATEGORI_A
    if p >= BATAS_BAWAH:
        return KATEGORI_B
    return KATEGORI_C


def persentase_kredensial(total):
    """(total / 319) x 100 sebagai Fraction eksak."""
    _cek_bilangan_bulat("Total nilai akhir", total, NILAI_MAKSIMUM)
    return Fraction(total * 100, NILAI_MAKSIMUM)


def bulatkan_persentase(persentase):
    """Persentase untuk TAMPILAN: Decimal 2 desimal (ROUND_HALF_UP). Jangan dipakai menentukan kategori."""
    p = _eksak(persentase)
    return (Decimal(p.numerator) / Decimal(p.denominator)).quantize(_DUA_DESIMAL, rounding=ROUND_HALF_UP)


def _cek_bilangan_bulat(nama, nilai, maks):
    if isinstance(nilai, bool) or not isinstance(nilai, int):
        raise TypeError(f"{nama} harus bilangan bulat.")
    if not 0 <= nilai <= maks:
        raise ValueError(f"{nama} harus 0-{maks} (diterima {nilai}).")


@dataclass(frozen=True)
class KomponenNilai:
    """Satu baris tabel penilaian akhir: Nilai Aspek (r) x Bobot (s) = Nilai Akhir (t)."""

    kode: str  # "a" / "b" / "c"
    label: str
    nilai: int | None  # None = belum final (BUKAN 0)
    nilai_maks: int
    bobot: int

    @property
    def final(self):
        return self.nilai is not None

    @property
    def nilai_berbobot(self):
        return None if self.nilai is None else self.nilai * self.bobot

    @property
    def nilai_berbobot_maks(self):
        return self.nilai_maks * self.bobot


@dataclass(frozen=True)
class HasilNilaiKredensial:
    komponen: tuple  # (a, b, c)
    is_final: bool
    total: int | None  # hanya terisi bila final
    persentase_exact: Fraction | None  # hanya terisi bila final; dasar penentuan kategori
    kategori: str | None  # hanya terisi bila final
    alasan_belum_siap: tuple = field(default_factory=tuple)
    maksimum: int = NILAI_MAKSIMUM

    @property
    def final(self):
        return self.is_final

    @property
    def persentase_tampil(self):
        """Decimal 2 desimal untuk ditampilkan (bukan dasar kategori)."""
        return None if self.persentase_exact is None else bulatkan_persentase(self.persentase_exact)

    def _komponen(self, kode):
        return next(k for k in self.komponen if k.kode == kode)

    # Akses singkat a/b/c dan nilai berbobotnya.
    a = property(lambda self: self._komponen("a").nilai)
    b = property(lambda self: self._komponen("b").nilai)
    c = property(lambda self: self._komponen("c").nilai)
    weighted_a = property(lambda self: self._komponen("a").nilai_berbobot)
    weighted_b = property(lambda self: self._komponen("b").nilai_berbobot)
    weighted_c = property(lambda self: self._komponen("c").nilai_berbobot)


def hitung_nilai_kredensial(*, a, b, c, alasan_belum_siap=()):
    """Nilai kredensial keseluruhan.

    - a, b, c: Nilai Aspek FINAL (int) atau None bila aspek tersebut belum final. None tidak
      pernah diperlakukan sebagai 0.
    - alasan_belum_siap: alasan prasyarat yang belum terpenuhi (Identitas, Legalitas, NEEDS_REVIEW,
      dst.). Bila ada satu saja, hasil TIDAK final: total, persentase, dan kategori tidak diisi.
    """
    for nama, nilai, maks in (("Nilai Aspek a", a, NILAI_MAKS_A), ("Nilai Aspek b", b, NILAI_MAKS_B), ("Nilai Aspek c", c, NILAI_MAKS_C)):
        if nilai is not None:
            _cek_bilangan_bulat(nama, nilai, maks)
    komponen = (
        KomponenNilai("a", "Aspek Sumber Daya Manusia", a, NILAI_MAKS_A, BOBOT_SDM),
        KomponenNilai("b", "Aspek Sarana dan Prasarana", b, NILAI_MAKS_B, BOBOT_SARPRAS),
        KomponenNilai("c", "Aspek Lainnya", c, NILAI_MAKS_C, BOBOT_LAINNYA),
    )
    alasan = list(alasan_belum_siap)
    for k in komponen:
        if not k.final and not alasan:  # penjaga: nilai yang belum final selalu menahan hasil akhir
            alasan.append(f"Nilai Aspek ({k.kode}) belum final.")
    if alasan:
        return HasilNilaiKredensial(
            komponen=komponen, is_final=False, total=None, persentase_exact=None, kategori=None, alasan_belum_siap=tuple(alasan)
        )
    total = sum(k.nilai_berbobot for k in komponen)
    persentase = persentase_kredensial(total)
    return HasilNilaiKredensial(
        komponen=komponen,
        is_final=True,
        total=total,
        persentase_exact=persentase,
        kategori=kategori_kredensial(persentase),
    )
