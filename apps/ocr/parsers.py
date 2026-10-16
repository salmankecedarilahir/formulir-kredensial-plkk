"""Parser field dari teks mentah (fungsi murni, tanpa Django/DB).

Hasil parser hanyalah USULAN untuk diperiksa admin; tidak pernah menjadi data
final. Prinsipnya tidak menebak:

- tanggal hanya diambil bila didahului kata kunci yang jelas (mis. "berlaku
  sampai dengan"); tanggal tanpa konteks diabaikan;
- bila satu field punya beberapa kandidat berbeda -> dikosongkan dan diberi catatan;
- masa berlaku relatif ("berlaku 5 tahun") TIDAK pernah mengisi field tanggal_berakhir dan
  TIDAK pernah dihitung menjadi tanggal: sistem tidak menentukan sendiri makna tanggal akhir
  yang tidak tertulis eksplisit. Bila durasi DAN tanggal dasar sama-sama jelas, keduanya hanya
  dilaporkan apa adanya (kunci "info_durasi": tanggal_dasar_terdeteksi + durasi_terdeteksi) untuk
  membantu admin; admin yang menentukan dan mengonfirmasi tanggal berakhir;
- tanggal numerik dibaca hari-bulan-tahun (format Indonesia), tidak pernah bulan-hari.

Keluaran: dict berisi semua field (nilai None bila tidak ditemukan; tanggal dalam
format ISO "YYYY-MM-DD") = nilai yang benar-benar tertulis di dokumen, ditambah
"info_durasi" (dict informasi terdeteksi, bukan tanggal berakhir; {} bila tidak ada) dan
"catatan" (list string).
"""

import re
from datetime import date

from . import parser_daftar_dokter

VERSI_PARSER = "v3"

BULAN = {
    "januari": 1, "jan": 1,
    "februari": 2, "pebruari": 2, "feb": 2, "peb": 2,
    "maret": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mei": 5,
    "juni": 6, "jun": 6,
    "juli": 7, "jul": 7,
    "agustus": 8, "agu": 8, "agt": 8, "ags": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "okt": 10, "oct": 10,
    "november": 11, "nopember": 11, "nov": 11, "nop": 11,
    "desember": 12, "des": 12, "dec": 12,
}  # fmt: skip

_NAMA_BULAN = "|".join(sorted(BULAN, key=len, reverse=True))
TAHUN_MIN, TAHUN_MAKS = 1950, 2100

RE_TANGGAL = re.compile(
    rf"""
    \b(?P<h1>\d{{1,2}})\s*[-/.\s]\s*(?P<bulan>{_NAMA_BULAN})\.?\s*[-/.,\s]\s*(?P<t1>\d{{4}})\b   # 31 Januari 2028
    | \b(?P<h2>\d{{1,2}})[-/.](?P<b2>\d{{1,2}})[-/.](?P<t2>\d{{4}})\b                       # 31-01-2028
    | \b(?P<t3>\d{{4}})-(?P<b3>\d{{1,2}})-(?P<h3>\d{{1,2}})\b                                # 2028-01-31
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Kata kunci yang mendahului tanggal. Urutan tidak penting: yang dipakai adalah
# kata kunci terdekat sebelum tanggal.
_S_D = r"s\s*\.?\s*/?\s*d\b\.?"  # s.d. / s/d / sd / s.d
KATA_KUNCI_TANGGAL = {
    "tanggal_berakhir": [
        r"berlaku\s+(?:sampai|hingga|s\s*\.?\s*/?\s*d)",
        r"sampai\s+dengan(?:\s+tanggal)?",
        rf"\b{_S_D}(?:\s+tanggal)?",
        r"hingga(?:\s+tanggal)?",
        r"berakhir(?:\s+pada)?(?:\s+tanggal)?",
        r"masa\s+berlaku(?:\s+izin)?\s*(?:sampai|hingga|berakhir)?",
        r"berlaku\s+s/d",
        r"(?:tanggal|tgl\.?)\s+(?:kedaluwarsa|kadaluarsa|kadaluwarsa|kedaluarsa|berakhir)",
        r"valid\s+until",
    ],
    "tanggal_mulai_berlaku": [
        r"berlaku\s+(?:mulai|sejak|dari|terhitung)(?:\s+(?:tanggal|tgl\.?))?",
        r"mulai\s+berlaku(?:\s+(?:tanggal|tgl\.?))?",
        r"terhitung\s+(?:mulai|sejak)(?:\s+(?:tanggal|tgl\.?))?",
        r"sejak\s+(?:tanggal|tgl\.?)",
        r"\btmt\.?",
    ],
    "tanggal_terbit": [
        r"ditetapkan\s+di\s+[^\n,]{1,40}[,\s]+(?:pada\s+)?(?:tanggal|tgl\.?)?",
        r"ditetapkan(?:\s+pada)?(?:\s+tanggal)?",
        r"diterbitkan(?:\s+pada)?(?:\s+tanggal)?",
        r"dikeluarkan(?:\s+pada)?(?:\s+tanggal)?",
        r"(?:tanggal|tgl\.?)\s+(?:terbit|penerbitan|ditetapkan)",
        r"pada\s+tanggal",
    ],
}
_RE_KATA_KUNCI = {
    field: [re.compile(pola, re.IGNORECASE) for pola in daftar] for field, daftar in KATA_KUNCI_TANGGAL.items()
}
JARAK_MAKS_KATA_KUNCI = 40  # karakter antara akhir kata kunci dan awal tanggal


def _buat_tanggal(tahun, bulan, hari):
    try:
        tahun, bulan, hari = int(tahun), int(bulan), int(hari)
        if not TAHUN_MIN <= tahun <= TAHUN_MAKS:
            return None
        return date(tahun, bulan, hari)
    except (TypeError, ValueError):
        return None


def _tanggal_dari_match(m):
    if m.group("bulan"):
        return _buat_tanggal(m.group("t1"), BULAN[m.group("bulan").lower()], m.group("h1"))
    if m.group("h2"):
        return _buat_tanggal(m.group("t2"), m.group("b2"), m.group("h2"))
    return _buat_tanggal(m.group("t3"), m.group("b3"), m.group("h3"))


def cari_tanggal(teks):
    """Semua tanggal valid di teks: list (awal, akhir, date)."""
    hasil = []
    for m in RE_TANGGAL.finditer(teks or ""):
        tanggal = _tanggal_dari_match(m)
        if tanggal is not None:
            hasil.append((m.start(), m.end(), tanggal))
    return hasil


def parse_tanggal(teks):
    """Satu tanggal dari string pendek, atau None (tidak ditebak)."""
    ditemukan = cari_tanggal(teks)
    return ditemukan[0][2] if len(ditemukan) == 1 else None


def _kategori_tanggal(teks, awal_tanggal, batas_kiri):
    """Field untuk tanggal pada posisi `awal_tanggal`: kata kunci terdekat di sebelah kirinya.

    Kata kunci yang berada sebelum tanggal lain (`batas_kiri`) tidak dipakai,
    agar "berlaku dari A sampai dengan B" memberi A=mulai, B=berakhir.
    """
    terbaik = None  # (akhir kata kunci, field)
    awal_jendela = max(batas_kiri, awal_tanggal - JARAK_MAKS_KATA_KUNCI - 60)
    jendela = teks[awal_jendela:awal_tanggal]
    for field, daftar in _RE_KATA_KUNCI.items():
        for pola in daftar:
            for m in pola.finditer(jendela):
                akhir = awal_jendela + m.end()
                sela = teks[akhir:awal_tanggal]
                if len(sela) > JARAK_MAKS_KATA_KUNCI or not re.fullmatch(r"[\s:：,.\-]*(?:tanggal|tgl\.?)?[\s:：,.\-]*", sela, re.IGNORECASE):
                    continue
                if terbaik is None or akhir > terbaik[0]:
                    terbaik = (akhir, field)
    return terbaik[1] if terbaik else None


def _tanggal_per_field(teks, field_dicari, catatan):
    kandidat = {field: [] for field in field_dicari}
    batas_kiri = 0
    for awal, akhir, tanggal in cari_tanggal(teks):
        field = _kategori_tanggal(teks, awal, batas_kiri)
        batas_kiri = akhir
        if field in kandidat:
            kandidat[field].append(tanggal)

    hasil = {}
    for field, daftar in kandidat.items():
        unik = sorted(set(daftar))
        if len(unik) == 1:
            hasil[field] = unik[0].isoformat()
        else:
            hasil[field] = None
            if len(unik) > 1:
                catatan.append(f"Ditemukan beberapa kandidat {field.replace('_', ' ')} yang berbeda; tidak dipilih otomatis.")
    return hasil


def _nilai_baris(teks, pola_label):
    """Nilai setelah label berformat "Label : nilai" (sisa baris), semua kemunculan."""
    pola = re.compile(rf"(?im)^[ \t]*(?:\d+[.)]\s*)?(?:{pola_label})[ \t]*[:：][ \t]*(?P<nilai>[^\n]+)")
    return [m.group("nilai").strip() for m in pola.finditer(teks or "")]


def _bersihkan_nomor(nilai):
    # Potong di kata yang menandai field lain pada baris yang sama.
    nilai = re.split(r"\s{3,}|\b(?:tanggal|tgl\.?|tentang|lampiran|sifat|perihal)\b", nilai, maxsplit=1, flags=re.IGNORECASE)[0]
    nilai = nilai.strip(" \t.,;:")
    return nilai[:150] if any(ch.isdigit() for ch in nilai) else None


def _pilih_satu(nilai, field, catatan):
    unik = list(dict.fromkeys(v for v in nilai if v))
    if len(unik) == 1:
        return unik[0]
    if len(unik) > 1:
        catatan.append(f"Ditemukan beberapa kandidat {field.replace('_', ' ')}; tidak dipilih otomatis.")
    return None


def _cari_nomor(teks, label_khusus, catatan):
    # Label khusus (mis. "Nomor Izin", "Nomor SIP") lebih dipercaya daripada "Nomor" saja.
    # Rujukan peraturan ("Nomor 44 Tahun 2009") tidak cocok karena wajib ada tanda titik dua.
    khusus = [_bersihkan_nomor(v) for v in _nilai_baris(teks, label_khusus)]
    if any(khusus):
        return _pilih_satu(khusus, "nomor", catatan)
    umum = [_bersihkan_nomor(v) for v in _nilai_baris(teks, r"nomor|no\.?")]
    return _pilih_satu(umum, "nomor", catatan)


# ---------------------------------------------------------------------------
# Masa berlaku berupa durasi ("berlaku 5 tahun") -> informasi durasi + tanggal dasar (tanpa perhitungan)
# ---------------------------------------------------------------------------

ANGKA_KATA = {
    "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5,
    "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9, "sepuluh": 10,
}  # fmt: skip
_KATA_ANGKA = "|".join(ANGKA_KATA)
# Isi durasi hanya boleh angka/kata angka/kurung, mis. "5", "5 (lima)", "lima (5)".
RE_DURASI = re.compile(
    rf"(?:masa\s+)?berlaku(?:nya)?\s+(?:selama\s+|untuk\s+(?:jangka\s+waktu\s+)?)?"
    rf"(?P<isi>(?:\d{{1,2}}|\b(?:{_KATA_ANGKA})\b|[()\s])+?)\s*tahun\b",
    re.IGNORECASE,
)
# Penanda bahwa durasi dihitung dari tanggal penetapan/penerbitan dokumen.
RE_DASAR_TERBIT = re.compile(
    r"sejak\s+(?:tanggal\s+)?(?:di(?:tetapkan|terbitkan|keluarkan)|penetapan|penerbitan)", re.IGNORECASE
)
DURASI_MAKS_TAHUN = 30


def _nilai_durasi(isi):
    nilai = {int(d) for d in re.findall(r"\d{1,2}", isi)}
    nilai |= {ANGKA_KATA[k.lower()] for k in re.findall(rf"\b(?:{_KATA_ANGKA})\b", isi, re.IGNORECASE)}
    if len(nilai) != 1:  # tidak ada angka, atau angka dan kata tidak sama ("5 (enam)")
        return None
    tahun = nilai.pop()
    return tahun if 1 <= tahun <= DURASI_MAKS_TAHUN else None


def cari_durasi_tahun(teks):
    """List (durasi_tahun, match) untuk setiap frasa "berlaku N tahun" yang terbaca jelas."""
    hasil = []
    for m in RE_DURASI.finditer(teks or ""):
        tahun = _nilai_durasi(m.group("isi"))
        if tahun is not None:
            hasil.append((tahun, m))
    return hasil


LABEL_DASAR = {"tanggal_mulai_berlaku": "tanggal mulai berlaku", "tanggal_terbit": "tanggal terbit/penetapan"}


def _info_durasi(teks, tanggal, catatan):
    """Durasi + tanggal dasar yang terdeteksi jelas, dilaporkan apa adanya TANPA menghitung tanggal.

    Tanggal dasar dianggap jelas bila: (a) tanggal mulai berlaku ditemukan tanpa ambigu, atau
    (b) frasa durasi menyebut dihitung "sejak tanggal ditetapkan/diterbitkan" dan tanggal terbit
    ditemukan tanpa ambigu. Selain itu tidak ada informasi yang dilaporkan.
    Tidak ada penambahan tahun/hari: tanggal berakhir ditentukan admin dari dokumen.
    """
    if tanggal.get("tanggal_berakhir"):
        return {}  # tanggal berakhir tertulis eksplisit di dokumen: durasi tidak diperlukan
    durasi = cari_durasi_tahun(teks)
    if not durasi:
        return {}
    nilai_durasi = {tahun for tahun, _ in durasi}
    if len(nilai_durasi) > 1:
        catatan.append("Ditemukan beberapa durasi masa berlaku yang berbeda; durasi tidak dilaporkan.")
        return {}
    tahun = nilai_durasi.pop()

    dasar = None
    if tanggal.get("tanggal_mulai_berlaku"):
        dasar = "tanggal_mulai_berlaku"
    elif tanggal.get("tanggal_terbit") and any(
        RE_DASAR_TERBIT.search(teks[m.end() : m.end() + 80]) for _, m in durasi
    ):
        dasar = "tanggal_terbit"
    if dasar is None:
        catatan.append(
            f"Masa berlaku tertulis sebagai durasi {tahun} tahun, tetapi tanggal dasarnya tidak jelas. "
            "Isi tanggal berakhir secara manual berdasarkan dokumen."
        )
        return {}

    catatan.append(
        f"Masa berlaku tertulis sebagai durasi ({tahun} tahun). Tanggal dasar dan durasi terdeteksi dapat "
        "membantu menentukan tanggal berakhir, tetapi tanggal berakhir tidak dihitung otomatis: "
        "admin harus mengisi dan mengonfirmasinya sendiri."
    )
    return {
        "tanggal_dasar_terdeteksi": tanggal[dasar],
        "dasar": dasar,
        "durasi_terdeteksi": {"nilai": tahun, "satuan": "tahun"},
    }


def parse_izin_operasional(teks):
    catatan = []
    hasil = {"nomor": _cari_nomor(teks, r"nomor\s+izin(?:\s+operasional)?|no\.?\s+izin", catatan)}
    hasil.update(
        _tanggal_per_field(teks, ("tanggal_terbit", "tanggal_mulai_berlaku", "tanggal_berakhir"), catatan)
    )
    hasil["info_durasi"] = _info_durasi(teks or "", hasil, catatan)
    hasil["catatan"] = catatan
    return hasil


def _bersihkan_nama(nilai):
    nilai = re.split(r"\s{3,}|\b(?:nomor|no\.|tempat|alamat|tanggal|tgl\.?)\b", nilai, maxsplit=1, flags=re.IGNORECASE)[0]
    nilai = nilai.strip(" \t.,;:")
    return nilai[:150] if sum(ch.isalpha() for ch in nilai) >= 3 else None


def parse_sip(teks):
    catatan = []
    nama = [_bersihkan_nama(v) for v in _nilai_baris(teks, r"nama(?:\s+(?:lengkap|dokter|tenaga\s+medis))?|diberikan\s+kepada|kepada")]
    hasil = {
        "nama_dokter": _pilih_satu(nama, "nama dokter", catatan),
        "nomor": _cari_nomor(teks, r"nomor\s+sip|no\.?\s+sip|nomor\s+surat\s+izin\s+praktik", catatan),
    }
    tanggal = _tanggal_per_field(teks, ("tanggal_terbit", "tanggal_mulai_berlaku", "tanggal_berakhir"), catatan)
    # SIP tidak memiliki field "mulai berlaku"; tanggal itu hanya dipakai sebagai tanggal dasar informasi durasi.
    hasil.update(tanggal_terbit=tanggal["tanggal_terbit"], tanggal_berakhir=tanggal["tanggal_berakhir"])
    hasil["info_durasi"] = _info_durasi(teks or "", tanggal, catatan)
    hasil["catatan"] = catatan
    return hasil


CATATAN_REKAP_SIP = (
    "Rekap SIP Dokter hanya dibaca sebagai teks pendukung. Tidak ada data dokter individual yang dibuat dan "
    "teks ini tidak memengaruhi nilai."
)


def parse_rekap_sip(teks):
    """Rekap SIP Dokter (Aspek SDM): sengaja TIDAK mengekstrak dokter/nomor SIP per baris.

    Keluaran hanya catatan. Daftar nama dokter dan nomor SIP tetap dibaca manusia dari dokumen asli;
    teks mentah (append-only) disimpan sebagai informasi pendukung dan tidak menjadi dasar nilai.
    """
    return {"catatan": [CATATAN_REKAP_SIP]}


PARSER = {
    "IZIN_OPERASIONAL": parse_izin_operasional,
    "SIP": parse_sip,
    # Daftar dokter aktif (Tahap 4): kandidat dokter per baris, lihat parser_daftar_dokter.
    "DAFTAR_DOKTER_AKTIF": parser_daftar_dokter.parse_daftar_dokter,
    # Rekap SIP Dokter (Aspek SDM, input jumlah): hanya teks pendukung, tanpa kandidat dokter.
    "REKAP_SIP_DOKTER": parse_rekap_sip,
}
VERSI_PER_JENIS = {"DAFTAR_DOKTER_AKTIF": parser_daftar_dokter.VERSI_PARSER}


def parse(jenis, teks):
    """Jalankan parser untuk jenis dokumen. Kembalikan (nama_parser, hasil)."""
    return f"{jenis.lower()}/{VERSI_PER_JENIS.get(jenis, VERSI_PARSER)}", PARSER[jenis](teks or "")
