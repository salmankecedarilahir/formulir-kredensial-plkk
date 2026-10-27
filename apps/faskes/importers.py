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

from django.db.models import Count
from django.utils import timezone

from . import xlsx_stream
from .models import AWALAN_KODE_FASKES_BARU, Faskes, KantorCabang, Wilayah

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
MAKS_PANJANG_KANTOR = KantorCabang._meta.get_field("nama").max_length

# Preset master PLKK aktif 11 Kanwil (header dikonfirmasi dari file data/raw/PLKK_AKTIF_11_KANWIL.xlsx):
#   nama_wilayah            -> Wilayah.nama
#   nama_kantor             -> KantorCabang.nama  (Kantor Cabang)
#   KODE PLKK (kode faskes) -> Faskes.kode_faskes (identitas utama, unik nasional)
#   NAMA PLKK (faskes)      -> Faskes.nama_faskes
# Kolom lain (NO, STATUS PKS) sengaja tidak dibaca dan tidak disimpan.
PRESET_MASTER_PLKK = {
    "kolom_kode": "KODE PLKK (kode faskes)",
    "kolom_nama": "NAMA PLKK (faskes)",
    "kolom_wilayah": "nama_wilayah",
    "kolom_kantor": "nama_kantor",
}


class ImportFaskesError(Exception):
    """Kesalahan yang menghentikan import sebelum ada data yang disimpan."""


@dataclass(frozen=True)
class KolomMapping:
    kode: str
    nama: str
    wilayah: str | None = None  # None -> semua baris memakai wilayah tetap
    kantor: str | None = None  # None -> file tidak memiliki kolom Kantor Cabang


@dataclass(frozen=True)
class BarisFaskes:
    baris: int  # nomor baris di Excel (1-based)
    wilayah: str
    kode: str
    nama: str
    kantor: str = ""  # Kantor Cabang; kosong bila file tidak memiliki kolom kantor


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
    # kode -> baris dengan wilayah/kantor berbeda (satu kode hanya boleh punya satu lokasi); tidak masuk `unik`.
    konflik_lokasi: dict[str, list[BarisFaskes]] = field(default_factory=dict)


@dataclass(frozen=True)
class FaskesLama:
    """Faskes di database yang kodenya tidak ada di file master (tidak pernah dihapus oleh import)."""

    kode: str
    nama: str
    wilayah: str
    jumlah_kredensial: int


@dataclass
class HasilSimpan:
    wilayah_baru: int = 0
    kantor_baru: int = 0
    faskes_baru: int = 0
    faskes_diperbarui: int = 0  # nama dan/atau kantor berubah
    faskes_tetap: int = 0
    nama_berubah: int = 0  # bagian dari faskes_diperbarui
    kantor_diisi: int = 0  # bagian dari faskes_diperbarui: kantor semula kosong
    kantor_dipindah: int = 0  # bagian dari faskes_diperbarui: kantor semula berbeda
    # Faskes di database dengan kode sama tetapi WILAYAH berbeda dari file: dilewati (tidak dipindah otomatis).
    konflik_wilayah: list = field(default_factory=list)  # [(BarisFaskes, Faskes)]
    existing_only: list = field(default_factory=list)  # [FaskesLama]
    nama_sama_kode_beda: list = field(default_factory=list)  # [(FaskesLama, BarisFaskes)] hanya informasi

    @property
    def cocok(self) -> int:
        return self.faskes_tetap + self.faskes_diperbarui

    @property
    def existing_only_dipakai(self) -> list:
        return [f for f in self.existing_only if f.jumlah_kredensial]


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


def _alasan_tidak_valid(kode: str, nama: str, wilayah: str, kantor: str | None = None) -> str | None:
    """`kantor=None` berarti file tidak memiliki kolom kantor (tidak diperiksa); string kosong berarti sel kosong."""
    bidang = [("kode", kode), ("nama", nama), ("wilayah", wilayah)] + ([("kantor", kantor)] if kantor is not None else [])
    kosong = [label for label, nilai in bidang if not nilai]
    if kosong:
        return f"{', '.join(kosong)} kosong"
    batas = [("kode", kode, MAKS_PANJANG_KODE), ("nama", nama, MAKS_PANJANG_NAMA), ("wilayah", wilayah, MAKS_PANJANG_WILAYAH)]
    if kantor is not None:
        batas.append(("kantor", kantor, MAKS_PANJANG_KANTOR))
    for label, nilai, maks in batas:
        if len(nilai) > maks:
            return f"{label} lebih dari {maks} karakter"
    if kode.upper().startswith(AWALAN_KODE_FASKES_BARU):
        return f"kode memakai awalan {AWALAN_KODE_FASKES_BARU!r} yang dicadangkan untuk kode sementara faskes baru"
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
    kolom = [mapping.kode, mapping.nama] + ([mapping.wilayah] if mapping.wilayah else []) + ([mapping.kantor] if mapping.kantor else [])
    jumlah_awal = max(MAKS_BARIS_PENCARIAN_HEADER, baris_header or 0)
    nomor_header, header = cari_header(baris_awal(path, sheet, jumlah_awal), kolom, baris_header)

    i_kode = _indeks_kolom(header, mapping.kode)
    i_nama = _indeks_kolom(header, mapping.nama)
    i_wilayah = _indeks_kolom(header, mapping.wilayah) if mapping.wilayah else None
    i_kantor = _indeks_kolom(header, mapping.kantor) if mapping.kantor else None
    wilayah_tetap = rapikan_teks(wilayah_tetap) if wilayah_tetap is not None else None
    dibaca = {i for i in (i_kode, i_nama, i_wilayah, i_kantor) if i is not None}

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
        kantor = None if i_kantor is None else _nilai_bersih(row.get(i_kantor))

        if not kode and not nama and (i_wilayah is None or not wilayah) and not kantor:
            hasil.baris_kosong += 1
            continue

        alasan = _alasan_tidak_valid(kode, nama, wilayah, kantor)
        if alasan:
            hasil.tidak_valid.append((nomor, alasan))
            continue

        if isinstance(sel_kode, (int, float)) and not isinstance(sel_kode, bool):
            hasil.kode_numerik += 1
        hasil.records.append(BarisFaskes(baris=nomor, wilayah=wilayah, kode=kode, nama=nama, kantor=kantor or ""))
    return hasil


def deduplikasi(records: list[BarisFaskes]) -> HasilDeduplikasi:
    """Buang duplikat identik (wilayah + kode + nama) dan deteksi konflik.

    Nama dibandingkan setelah whitespace dirapikan dan tanpa membedakan huruf
    besar/kecil; baris pertama yang dipertahankan. Satu kode pada wilayah yang
    sama dengan lebih dari satu nama adalah KONFLIK (tidak ditebak/ditimpa).
    Satu nama dengan beberapa kode hanya dilaporkan, karena kunci faskes adalah
    kode (nama tidak pernah menjadi kunci).

    Satu kode hanya boleh memiliki SATU lokasi (wilayah + kantor): kode yang muncul
    dengan wilayah/kantor berbeda dikeluarkan dari `unik` ke `konflik_lokasi`
    (tidak ditebak, tidak diimport).
    """
    per_kunci: dict[tuple[str, str], list[BarisFaskes]] = {}
    jumlah_duplikat = beda_kapitalisasi = 0
    lokasi_beda: dict[str, list[BarisFaskes]] = {}  # kode+nama sama tetapi kantor berbeda: bukan duplikat identik
    for record in records:
        varian = per_kunci.setdefault((_kunci(record.wilayah), record.kode), [])
        sama = next((v for v in varian if _kunci(v.nama) == _kunci(record.nama)), None)
        if sama is None:
            varian.append(record)
            continue
        if _kunci(sama.kantor) != _kunci(record.kantor):
            lokasi_beda.setdefault(record.kode, [sama]).append(record)
            continue
        jumlah_duplikat += 1
        if sama.nama != record.nama:
            beda_kapitalisasi += 1

    unik = [varian[0] for varian in per_kunci.values() if len(varian) == 1]
    konflik = {(varian[0].wilayah, kode): varian for (_, kode), varian in per_kunci.items() if len(varian) > 1}

    per_kode: dict[str, list[BarisFaskes]] = defaultdict(list)
    for record in unik:
        per_kode[record.kode].append(record)
    konflik_lokasi = {kode: varian for kode, varian in per_kode.items() if len(varian) > 1}
    konflik_lokasi.update(lokasi_beda)
    if konflik_lokasi:
        unik = [r for r in unik if r.kode not in konflik_lokasi]

    per_nama: dict[tuple[str, str], list[BarisFaskes]] = defaultdict(list)
    for record in unik:
        per_nama[(_kunci(record.wilayah), _kunci(record.nama))].append(record)
    nama_banyak_kode = {
        (varian[0].wilayah, varian[0].nama): varian for varian in per_nama.values() if len(varian) > 1
    }
    return HasilDeduplikasi(unik, jumlah_duplikat, beda_kapitalisasi, konflik, nama_banyak_kode, konflik_lokasi)


# ---------------------------------------------------------------------------
# Penyimpanan
# ---------------------------------------------------------------------------


def simpan_faskes(records: list[BarisFaskes], *, perbarui_nama: bool = False, kode_dikecualikan=()) -> HasilSimpan:
    """Rekonsiliasi master faskes dengan database; idempoten. Panggil di dalam transaksi.

    Identitas faskes adalah KODE (unik nasional); nama tidak pernah menjadi kunci. Per record:
      - kode belum ada                       -> dibuat (beserta wilayah/kantor cabang bila belum ada)
      - kode ada, wilayah sama               -> tetap, atau diperbarui (kantor; nama hanya dengan `perbarui_nama`)
      - kode ada, wilayah BERBEDA            -> konflik: dilewati dan dilaporkan (tidak dipindah otomatis)
    Bila nama di database berbeda dari file, nama TIDAK ditimpa kecuali `perbarui_nama=True`; tanpa itu import
    dihentikan sebelum ada perubahan.

    TIDAK ADA penghapusan. Faskes di database yang kodenya tidak ada di file dilaporkan sebagai `existing_only`
    (beserta jumlah kredensial yang memakainya) untuk keputusan manual; record-nya tetap utuh sehingga histori
    kredensial tidak rusak. `kode_dikecualikan`: kode yang ada di file tetapi dibuang sebelumnya (konflik),
    agar tidak salah dilaporkan sebagai existing_only.
    """
    hasil = HasilSimpan()
    wilayah_per_kunci = {_kunci(w.nama): w for w in Wilayah.objects.all()}
    kantor_per_kunci = {(k.wilayah_id, _kunci(k.nama)): k for k in KantorCabang.objects.all()}
    # Hanya master: entri faskes baru (kode sementara) tidak pernah direkonsiliasi, diubah, atau dilaporkan di sini.
    faskes_ada = {f.kode_faskes: f for f in Faskes.objects.master().select_related("wilayah", "kantor")}

    layak = []
    for record in records:
        faskes = faskes_ada.get(record.kode)
        wilayah = wilayah_per_kunci.get(_kunci(record.wilayah))
        if faskes is not None and (wilayah is None or faskes.wilayah_id != wilayah.pk):
            hasil.konflik_wilayah.append((record, faskes))
            continue
        layak.append(record)

    # Entri faskes baru dari versi PR #28 berkode isian pengguna, jadi bisa sama dengan kode resmi di file. Entri itu tidak pernah
    # dijadikan master otomatis: import dihentikan sebelum ada perubahan dan keputusan diserahkan ke operator.
    kode_faskes_baru = {k.upper() for k in Faskes.objects.faskes_baru().values_list("kode_faskes", flat=True)}
    bentrok = [r for r in layak if r.kode.upper() in kode_faskes_baru]
    if bentrok:
        daftar = "\n".join(f'  {r.wilayah} / {r.kode}: "{r.nama}" (file, baris {r.baris})' for r in bentrok[:20])
        raise ImportFaskesError(
            f"{len(bentrok)} kode di file sudah dipakai entri faskes baru (diisi pengguna, belum diverifikasi):\n{daftar}\n"
            "Import dihentikan sebelum ada perubahan. Faskes baru tidak dijadikan master otomatis; tangani secara manual."
        )

    perubahan_nama = [
        (faskes_ada[r.kode], r) for r in layak if r.kode in faskes_ada and _kunci(faskes_ada[r.kode].nama_faskes) != _kunci(r.nama)
    ]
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

    for nama in dict.fromkeys(r.wilayah for r in layak):
        if _kunci(nama) not in wilayah_per_kunci:
            wilayah_per_kunci[_kunci(nama)] = Wilayah.objects.create(nama=nama)
            hasil.wilayah_baru += 1
    for r in layak:
        if not r.kantor:
            continue
        kunci = (wilayah_per_kunci[_kunci(r.wilayah)].pk, _kunci(r.kantor))
        if kunci not in kantor_per_kunci:
            kantor_per_kunci[kunci] = KantorCabang.objects.create(wilayah_id=kunci[0], nama=r.kantor)
            hasil.kantor_baru += 1

    sekarang = timezone.now()
    baru, diperbarui = [], []
    for record in layak:
        wilayah = wilayah_per_kunci[_kunci(record.wilayah)]
        kantor = kantor_per_kunci[(wilayah.pk, _kunci(record.kantor))] if record.kantor else None
        faskes = faskes_ada.get(record.kode)
        if faskes is None:
            baru.append(Faskes(wilayah=wilayah, kantor=kantor, kode_faskes=record.kode, nama_faskes=record.nama))
            continue
        berubah = False
        if _kunci(faskes.nama_faskes) != _kunci(record.nama):
            faskes.nama_faskes = record.nama
            hasil.nama_berubah += 1
            berubah = True
        if kantor is not None and faskes.kantor_id != kantor.pk:
            if faskes.kantor_id is None:
                hasil.kantor_diisi += 1
            else:
                hasil.kantor_dipindah += 1
            faskes.kantor = kantor
            berubah = True
        if berubah:
            faskes.updated_at = sekarang  # bulk_update tidak mengisi auto_now
            diperbarui.append(faskes)
        else:
            hasil.faskes_tetap += 1

    Faskes.objects.bulk_create(baru, batch_size=500)
    Faskes.objects.bulk_update(diperbarui, ["nama_faskes", "kantor", "updated_at"], batch_size=500)
    hasil.faskes_baru = len(baru)
    hasil.faskes_diperbarui = len(diperbarui)
    _laporan_existing_only(hasil, records, faskes_ada, wilayah_per_kunci, set(kode_dikecualikan))
    return hasil


def _laporan_existing_only(hasil, records, faskes_ada, wilayah_per_kunci, kode_dikecualikan):
    """Faskes lama pada wilayah yang ada di file, tetapi kodenya tidak ada di file. Hanya laporan (read-only)."""
    kode_file = {r.kode for r in records} | kode_dikecualikan
    wilayah_file = {wilayah_per_kunci[_kunci(r.wilayah)].pk for r in records}
    lama = [f for kode, f in faskes_ada.items() if kode not in kode_file and f.wilayah_id in wilayah_file]
    if not lama:
        return
    jumlah = dict(
        Faskes.objects.filter(pk__in=[f.pk for f in lama]).annotate(n=Count("kredensial")).values_list("pk", "n")
    )
    hasil.existing_only = sorted(
        (FaskesLama(f.kode_faskes, f.nama_faskes, f.wilayah.nama, jumlah.get(f.pk, 0)) for f in lama),
        key=lambda x: (x.wilayah, x.nama, x.kode),
    )
    per_nama = defaultdict(list)
    for r in records:
        per_nama[_kunci(r.nama)].append(r)
    for f in hasil.existing_only:
        for r in per_nama.get(_kunci(f.nama), []):
            if r.kode != f.kode:
                hasil.nama_sama_kode_beda.append((f, r))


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
