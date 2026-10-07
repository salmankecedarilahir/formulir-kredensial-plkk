"""ETL master faskes dari file Excel (.xlsx).

Alur: cari baris header -> baca sheet secara streaming hanya untuk kolom
kode/nama/wilayah (file sumber tidak pernah diubah) -> rapikan whitespace ->
buang duplikat identik (wilayah + kode + nama) -> deteksi konflik (satu kode di
satu wilayah dengan nama berbeda) -> simpan (upsert per wilayah + kode).

MAPPING KOLOM (dikonfirmasi dari data/raw/DKI JAKARTA.xlsx)
-----------------------------------------------------------
File tersebut adalah data klaim (122.177 baris x 94 kolom, satu baris per
klaim, berisi data pribadi), bukan daftar faskes. Master faskes diambil dari:

  nama_wilayah      -> Wilayah.nama         (satu nilai: "DKI JAKARTA")
  kode_faskes_detil -> Faskes.kode_faskes   (tersimpan sebagai teks)
  nama_faskes_detil -> Faskes.nama_faskes   (tepat satu nama per kode)

`nama_faskes_awal` tidak dipakai: berisi teks "NULL" pada ~27 ribu baris dan
satu kode dapat memiliki banyak nama awal. Detail: docs/ARSITEKTUR.md.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path

from django.utils import timezone

from . import xlsx_stream
from .models import Faskes, Wilayah

DEFAULT_KOLOM_KODE: str | None = "kode_faskes_detil"
DEFAULT_KOLOM_NAMA: str | None = "nama_faskes_detil"
DEFAULT_KOLOM_WILAYAH: str | None = "nama_wilayah"

# Penanda "kosong" yang dipakai sistem sumber (mis. kolom nama_faskes_awal berisi
# teks "NULL"). Dibandingkan tanpa membedakan huruf besar/kecil.
PENANDA_KOSONG = {"null"}

MAKS_BARIS_PENCARIAN_HEADER = 20
INTERVAL_PROGRES = 20_000

MAKS_PANJANG_KODE = Faskes._meta.get_field("kode_faskes").max_length
MAKS_PANJANG_NAMA = Faskes._meta.get_field("nama_faskes").max_length
MAKS_PANJANG_WILAYAH = Wilayah._meta.get_field("nama").max_length


class ImportFaskesError(Exception):
    """Kesalahan yang menghentikan import sebelum ada data yang disimpan."""


@dataclass(frozen=True)
class KolomMapping:
    kode: str
    nama: str
    wilayah: str | None = None  # None -> semua baris memakai wilayah tetap


@dataclass(frozen=True)
class BarisFaskes:
    baris: int  # nomor baris di Excel (1-based)
    wilayah: str
    kode: str
    nama: str


@dataclass
class HasilEkstraksi:
    sheet: str
    baris_header: int  # nomor baris di Excel (1-based)
    jumlah_baris: int = 0  # seluruh baris setelah header
    baris_kosong: int = 0  # kode, nama, dan wilayah kosong semua
    tidak_valid: list[tuple[int, str]] = field(default_factory=list)
    kode_numerik: int = 0  # sel kode bertipe angka (leading zero mungkin hilang)
    whitespace_dirapikan: int = 0  # sel kode/nama/wilayah yang spasinya dirapikan
    records: list[BarisFaskes] = field(default_factory=list)


@dataclass
class HasilDeduplikasi:
    unik: list[BarisFaskes]
    jumlah_duplikat: int
    beda_kapitalisasi: int  # bagian dari duplikat yang hanya berbeda huruf besar/kecil
    konflik: dict[tuple[str, str], list[BarisFaskes]]  # (wilayah, kode) -> nama-nama berbeda
    nama_banyak_kode: dict[tuple[str, str], list[BarisFaskes]]  # (wilayah, nama) -> beberapa kode


@dataclass
class HasilSimpan:
    wilayah_baru: int = 0
    faskes_baru: int = 0
    faskes_diperbarui: int = 0
    faskes_tetap: int = 0


@dataclass
class StatistikKolom:
    indeks: int
    judul: str
    terisi: int = 0
    penanda_kosong: int = 0  # sel berisi penanda kosong seperti "NULL"
    tipe: Counter = field(default_factory=Counter)
    contoh: Counter | None = None  # hanya untuk kolom yang diminta
    _unik: set = field(default_factory=set, repr=False)

    @property
    def unik(self) -> int:
        return len(self._unik)


def rapikan_teks(nilai) -> str:
    """Ubah nilai sel menjadi teks: trim dan satukan whitespace berlebih.

    Angka bulat yang tersimpan sebagai float (mis. 1234.0) ditulis "1234".
    Isi teks tidak diubah selain whitespace, agar makna data tetap sama.
    """
    if nilai is None:
        return ""
    if isinstance(nilai, float) and nilai.is_integer():
        nilai = int(nilai)
    return " ".join(str(nilai).split())


def _kunci(nilai) -> str:
    """Kunci pembanding yang tidak peka huruf besar/kecil dan whitespace."""
    return rapikan_teks(nilai).casefold()


def _nilai_bersih(nilai) -> str:
    teks = rapikan_teks(nilai)
    return "" if teks.casefold() in PENANDA_KOSONG else teks


# ---------------------------------------------------------------------------
# Membaca workbook
# ---------------------------------------------------------------------------


def _cek_file(path) -> Path:
    path = Path(path)
    if not path.is_file():
        raise ImportFaskesError(f"File tidak ditemukan: {path}")
    if path.suffix.lower() != ".xlsx":
        raise ImportFaskesError(f"Hanya file .xlsx yang didukung: {path.name}")
    return path


def daftar_sheet(path) -> list[str]:
    try:
        return xlsx_stream.daftar_sheet(_cek_file(path))
    except xlsx_stream.XlsxError as exc:
        raise ImportFaskesError(str(exc)) from exc


def pilih_sheet(nama_sheet: list[str], sheet: str | None) -> str:
    if sheet is not None:
        if sheet not in nama_sheet:
            raise ImportFaskesError(f"Sheet {sheet!r} tidak ada. Sheet tersedia: {nama_sheet}")
        return sheet
    if len(nama_sheet) == 1:
        return nama_sheet[0]
    raise ImportFaskesError(f"File memiliki beberapa sheet {nama_sheet}. Tentukan sheet dengan --sheet.")


def iter_baris(path, sheet: str, kolom: set[int] | None = None):
    """Yield (nomor_baris, {indeks_kolom: nilai}) secara streaming."""
    try:
        yield from xlsx_stream.iter_baris(path, sheet, kolom)
    except xlsx_stream.XlsxError as exc:
        raise ImportFaskesError(str(exc)) from exc


def baris_awal(path, sheet: str, jumlah: int = MAKS_BARIS_PENCARIAN_HEADER) -> list[tuple[int, dict]]:
    with closing(iter_baris(path, sheet)) as rows:
        return list(islice(rows, jumlah))


# ---------------------------------------------------------------------------
# Header & ekstraksi
# ---------------------------------------------------------------------------


def cari_header(rows: list[tuple[int, dict]], kolom: list[str], baris_header: int | None = None):
    """Kembalikan (nomor_baris_header, isi_header) yang memuat semua `kolom`."""
    if baris_header is not None:
        row = next((r for nomor, r in rows if nomor == baris_header), None)
        if row is None:
            raise ImportFaskesError(f"Baris header {baris_header} tidak ditemukan.")
        tersedia = {_kunci(v) for v in row.values()}
        hilang = [k for k in kolom if _kunci(k) not in tersedia]
        if hilang:
            header = [rapikan_teks(v) for _, v in sorted(row.items()) if rapikan_teks(v)]
            raise ImportFaskesError(f"Kolom {hilang} tidak ada di baris {baris_header}. Isi baris tersebut: {header}")
        return baris_header, row

    dicari = {_kunci(k) for k in kolom}
    for nomor, row in rows:
        if dicari <= {_kunci(v) for v in row.values()}:
            return nomor, row
    raise ImportFaskesError(
        f"Tidak ditemukan baris header yang memuat kolom {kolom} pada "
        f"{MAKS_BARIS_PENCARIAN_HEADER} baris pertama. Periksa nama kolom dengan --inspeksi "
        "atau tentukan --baris-header."
    )


def tebak_header(rows: list[tuple[int, dict]]) -> int | None:
    """Tebakan baris header: baris dengan sel terisi terbanyak di awal sheet
    (judul laporan di atas header biasanya hanya mengisi satu sel)."""
    terisi = [(sum(1 for v in row.values() if rapikan_teks(v)), nomor) for nomor, row in rows]
    terbanyak = max((jumlah for jumlah, _ in terisi), default=0)
    return next((nomor for jumlah, nomor in terisi if jumlah == terbanyak), None) if terbanyak else None


def _indeks_kolom(header: dict, nama_kolom: str) -> int:
    posisi = [i for i, v in header.items() if _kunci(v) == _kunci(nama_kolom)]
    if not posisi:
        raise ImportFaskesError(f"Kolom {nama_kolom!r} tidak ada pada baris header.")
    if len(posisi) > 1:
        raise ImportFaskesError(f"Kolom {nama_kolom!r} muncul lebih dari sekali pada baris header.")
    return posisi[0]


def _alasan_tidak_valid(kode: str, nama: str, wilayah: str) -> str | None:
    kosong = [label for label, nilai in (("kode", kode), ("nama", nama), ("wilayah", wilayah)) if not nilai]
    if kosong:
        return f"{', '.join(kosong)} kosong"
    for label, nilai, maks in (
        ("kode", kode, MAKS_PANJANG_KODE),
        ("nama", nama, MAKS_PANJANG_NAMA),
        ("wilayah", wilayah, MAKS_PANJANG_WILAYAH),
    ):
        if len(nilai) > maks:
            return f"{label} lebih dari {maks} karakter"
    return None


def baca_faskes(
    path,
    mapping: KolomMapping,
    *,
    sheet: str | None = None,
    wilayah_tetap: str | None = None,
    baris_header: int | None = None,
    progres=None,
) -> HasilEkstraksi:
    """Baca kode/nama/wilayah faskes dari file Excel dan validasi per baris.

    Wilayah diambil dari kolom `mapping.wilayah`, atau bila kolom itu tidak ada,
    dari `wilayah_tetap` untuk seluruh baris (mis. file per provinsi).
    `progres(jumlah_baris)` dipanggil berkala untuk file besar.
    """
    if (mapping.wilayah is None) == (wilayah_tetap is None):
        raise ImportFaskesError("Tentukan salah satu: kolom wilayah, atau nama wilayah tetap.")

    sheet = pilih_sheet(daftar_sheet(path), sheet)
    kolom = [mapping.kode, mapping.nama] + ([mapping.wilayah] if mapping.wilayah else [])
    jumlah_awal = max(MAKS_BARIS_PENCARIAN_HEADER, baris_header or 0)
    nomor_header, header = cari_header(baris_awal(path, sheet, jumlah_awal), kolom, baris_header)

    i_kode = _indeks_kolom(header, mapping.kode)
    i_nama = _indeks_kolom(header, mapping.nama)
    i_wilayah = _indeks_kolom(header, mapping.wilayah) if mapping.wilayah else None
    wilayah_tetap = rapikan_teks(wilayah_tetap) if wilayah_tetap is not None else None
    dibaca = {i for i in (i_kode, i_nama, i_wilayah) if i is not None}

    hasil = HasilEkstraksi(sheet=sheet, baris_header=nomor_header)
    for nomor, row in iter_baris(path, sheet, dibaca):
        if nomor <= nomor_header:
            continue
        hasil.jumlah_baris += 1
        if progres and hasil.jumlah_baris % INTERVAL_PROGRES == 0:
            progres(hasil.jumlah_baris)

        mentah = [row.get(i) for i in dibaca]
        hasil.whitespace_dirapikan += sum(1 for v in mentah if isinstance(v, str) and v != rapikan_teks(v))

        sel_kode = row.get(i_kode)
        kode = _nilai_bersih(sel_kode)
        nama = _nilai_bersih(row.get(i_nama))
        wilayah = wilayah_tetap if i_wilayah is None else _nilai_bersih(row.get(i_wilayah))

        if not kode and not nama and (i_wilayah is None or not wilayah):
            hasil.baris_kosong += 1
            continue

        alasan = _alasan_tidak_valid(kode, nama, wilayah)
        if alasan:
            hasil.tidak_valid.append((nomor, alasan))
            continue

        if isinstance(sel_kode, (int, float)) and not isinstance(sel_kode, bool):
            hasil.kode_numerik += 1
        hasil.records.append(BarisFaskes(baris=nomor, wilayah=wilayah, kode=kode, nama=nama))
    return hasil


def deduplikasi(records: list[BarisFaskes]) -> HasilDeduplikasi:
    """Buang duplikat identik (wilayah + kode + nama) dan deteksi konflik.

    Nama dibandingkan setelah whitespace dirapikan dan tanpa membedakan huruf
    besar/kecil; baris pertama yang dipertahankan. Satu kode pada wilayah yang
    sama dengan lebih dari satu nama adalah KONFLIK (tidak ditebak/ditimpa).
    Satu nama dengan beberapa kode hanya dilaporkan, karena kunci faskes adalah
    wilayah + kode.
    """
    per_kunci: dict[tuple[str, str], list[BarisFaskes]] = {}
    jumlah_duplikat = beda_kapitalisasi = 0
    for record in records:
        varian = per_kunci.setdefault((_kunci(record.wilayah), record.kode), [])
        sama = next((v for v in varian if _kunci(v.nama) == _kunci(record.nama)), None)
        if sama is None:
            varian.append(record)
            continue
        jumlah_duplikat += 1
        if sama.nama != record.nama:
            beda_kapitalisasi += 1

    unik = [varian[0] for varian in per_kunci.values() if len(varian) == 1]
    konflik = {(varian[0].wilayah, kode): varian for (_, kode), varian in per_kunci.items() if len(varian) > 1}

    per_nama: dict[tuple[str, str], list[BarisFaskes]] = defaultdict(list)
    for record in unik:
        per_nama[(_kunci(record.wilayah), _kunci(record.nama))].append(record)
    nama_banyak_kode = {
        (varian[0].wilayah, varian[0].nama): varian for varian in per_nama.values() if len(varian) > 1
    }
    return HasilDeduplikasi(unik, jumlah_duplikat, beda_kapitalisasi, konflik, nama_banyak_kode)


# ---------------------------------------------------------------------------
# Penyimpanan
# ---------------------------------------------------------------------------


def simpan_faskes(records: list[BarisFaskes], *, perbarui_nama: bool = False) -> HasilSimpan:
    """Upsert faskes berdasarkan wilayah + kode_faskes. Panggil di dalam transaksi.

    Bila faskes (wilayah + kode) sudah ada dengan nama berbeda, nama TIDAK
    ditimpa kecuali `perbarui_nama=True`; tanpa itu import dihentikan sebelum
    ada perubahan. Faskes yang tidak ada lagi di file dibiarkan (tidak dihapus)
    karena bisa sudah dipakai oleh kredensial.
    """
    hasil = HasilSimpan()
    wilayah_per_kunci = {_kunci(w.nama): w for w in Wilayah.objects.all()}
    faskes_ada = {(f.wilayah_id, f.kode_faskes): f for f in Faskes.objects.select_related("wilayah")}

    perubahan_nama = []
    for record in records:
        wilayah = wilayah_per_kunci.get(_kunci(record.wilayah))
        faskes = faskes_ada.get((wilayah.pk, record.kode)) if wilayah else None
        if faskes is not None and _kunci(faskes.nama_faskes) != _kunci(record.nama):
            perubahan_nama.append((faskes, record))
    if perubahan_nama and not perbarui_nama:
        daftar = "\n".join(
            f'  {f.wilayah.nama} / {f.kode_faskes}: "{f.nama_faskes}" (database) vs "{r.nama}" (file, baris {r.baris})'
            for f, r in perubahan_nama[:20]
        )
        raise ImportFaskesError(
            f"{len(perubahan_nama)} faskes di database memiliki nama berbeda dengan file:\n{daftar}\n"
            "Nama tidak ditimpa otomatis. Periksa datanya; jika perubahan nama memang benar, "
            "jalankan ulang dengan --perbarui-nama."
        )

    for nama in dict.fromkeys(r.wilayah for r in records):
        if _kunci(nama) not in wilayah_per_kunci:
            wilayah_per_kunci[_kunci(nama)] = Wilayah.objects.create(nama=nama)
            hasil.wilayah_baru += 1

    sekarang = timezone.now()
    baru, diperbarui = [], []
    for record in records:
        wilayah = wilayah_per_kunci[_kunci(record.wilayah)]
        faskes = faskes_ada.get((wilayah.pk, record.kode))
        if faskes is None:
            baru.append(Faskes(wilayah=wilayah, kode_faskes=record.kode, nama_faskes=record.nama))
        elif _kunci(faskes.nama_faskes) != _kunci(record.nama):
            faskes.nama_faskes = record.nama
            faskes.updated_at = sekarang  # bulk_update tidak mengisi auto_now
            diperbarui.append(faskes)
        else:
            hasil.faskes_tetap += 1

    Faskes.objects.bulk_create(baru, batch_size=500)
    Faskes.objects.bulk_update(diperbarui, ["nama_faskes", "updated_at"], batch_size=500)
    hasil.faskes_baru = len(baru)
    hasil.faskes_diperbarui = len(diperbarui)
    return hasil


# ---------------------------------------------------------------------------
# Inspeksi
# ---------------------------------------------------------------------------


def inspeksi_sheet(path, sheet: str, *, baris_header=None, kolom_contoh=(), progres=None):
    """Statistik per kolom (terisi, kosong, unik, tipe) tanpa menyimpan data.

    Nilai asli hanya dikumpulkan untuk kolom di `kolom_contoh`, agar data
    pribadi pada kolom lain tidak ikut ditampilkan.
    Kembalikan (nomor_baris_header, jumlah_baris_data, [StatistikKolom]).
    """
    awal = baris_awal(path, sheet, max(MAKS_BARIS_PENCARIAN_HEADER, baris_header or 0))
    nomor_header = baris_header if baris_header is not None else tebak_header(awal)
    header = next((row for nomor, row in awal if nomor == nomor_header), None)
    if header is None:
        return None, 0, []

    contoh = {_kunci(k) for k in kolom_contoh}
    statistik: dict[int, StatistikKolom] = {}

    def stat(indeks):
        if indeks not in statistik:
            judul = rapikan_teks(header.get(indeks))
            statistik[indeks] = StatistikKolom(
                indeks, judul, contoh=Counter() if judul and _kunci(judul) in contoh else None
            )
        return statistik[indeks]

    for indeks in header:
        stat(indeks)

    jumlah_baris = 0
    for nomor, row in iter_baris(path, sheet):
        if nomor <= nomor_header:
            continue
        jumlah_baris += 1
        if progres and jumlah_baris % INTERVAL_PROGRES == 0:
            progres(jumlah_baris)
        for indeks, nilai in row.items():
            teks = rapikan_teks(nilai)
            if not teks:
                continue
            s = stat(indeks)
            s.terisi += 1
            if teks.casefold() in PENANDA_KOSONG:
                s.penanda_kosong += 1
            s.tipe["teks" if isinstance(nilai, str) else "boolean" if isinstance(nilai, bool) else "angka"] += 1
            s._unik.add(hash(teks))
            if s.contoh is not None:
                s.contoh[teks] += 1
    return nomor_header, jumlah_baris, [statistik[i] for i in sorted(statistik)]
