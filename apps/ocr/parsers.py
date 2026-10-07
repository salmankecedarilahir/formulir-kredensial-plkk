"""Parser field dari teks mentah (fungsi murni, tanpa Django/DB).

Hasil parser hanyalah USULAN untuk diperiksa admin; tidak pernah menjadi data
final. Prinsipnya tidak menebak:

- tanggal hanya diambil bila didahului kata kunci yang jelas (mis. "berlaku
  sampai dengan"); tanggal tanpa konteks diabaikan;
- bila satu field punya beberapa kandidat berbeda -> dikosongkan dan diberi catatan;
- masa berlaku relatif ("berlaku selama 5 tahun") TIDAK dihitung menjadi tanggal;
- tanggal numerik dibaca hari-bulan-tahun (format Indonesia), tidak pernah bulan-hari.

Keluaran: dict berisi semua field (nilai None bila tidak ditemukan), tanggal dalam
format ISO "YYYY-MM-DD", ditambah "catatan" (list string).
"""

import re
from datetime import date

VERSI_PARSER = "v1"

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
        r"terhitung\s+mulai(?:\s+(?:tanggal|tgl\.?))?",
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


def parse_izin_operasional(teks):
    catatan = []
    hasil = {"nomor": _cari_nomor(teks, r"nomor\s+izin(?:\s+operasional)?|no\.?\s+izin", catatan)}
    hasil.update(
        _tanggal_per_field(teks, ("tanggal_terbit", "tanggal_mulai_berlaku", "tanggal_berakhir"), catatan)
    )
    if hasil["tanggal_berakhir"] is None and re.search(r"berlaku\s+selama\s+\d+|berlaku\s+selama\s+\(?\w+\)?\s+tahun", teks or "", re.IGNORECASE):
        catatan.append("Masa berlaku tertulis sebagai durasi; tanggal berakhir tidak dihitung otomatis.")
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
    hasil.update(_tanggal_per_field(teks, ("tanggal_terbit", "tanggal_berakhir"), catatan))
    hasil["catatan"] = catatan
    return hasil


PARSER = {
    "IZIN_OPERASIONAL": parse_izin_operasional,
    "SIP": parse_sip,
}


def parse(jenis, teks):
    """Jalankan parser untuk jenis dokumen. Kembalikan (nama_parser, hasil)."""
    return f"{jenis.lower()}/{VERSI_PARSER}", PARSER[jenis](teks or "")
