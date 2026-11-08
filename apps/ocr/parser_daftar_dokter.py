"""Parser daftar dokter aktif dari teks mentah (fungsi murni, tanpa Django/DB).

Keluaran hanyalah KANDIDAT untuk Verifikasi Tahap 1 oleh admin, tidak pernah daftar
final. Prinsipnya tidak menebak:

- baris dianggap kandidat bila memuat gelar dokter ("dr.", "drg.", "Dr.") atau gelar
  spesialis ("Sp.xx"), atau diawali nomor urut diikuti teks nama;
- kategori/spesialisasi disarankan dari gelar ("dr." tanpa "Sp." -> dokter umum;
  "Sp.PD" -> penyakit dalam, dst.) atau dari kata kunci kolom keterangan;
- gelar yang tidak dikenal, beberapa spesialisasi berbeda pada satu baris, gelar dan
  kolom keterangan yang bertentangan, atau "Dr" berhuruf besar saja (dapat berarti
  doktor/S3) -> BELUM_TERKLASIFIKASI disertai catatan, bukan tebakan;
- nama disimpan seperti tertulis (beserta gelarnya); kolom lain hanya dibaca sebagai
  keterangan.

Keluaran `parse_daftar_dokter(teks)`:

    {
      "dokter": [
        {"nomor_baris": int, "teks_baris": str, "nama": str, "gelar": [str],
         "kategori": str, "spesialisasi": str, "spesialisasi_lainnya": str,
         "status_aktif": bool, "catatan": [str]},
        ...
      ],
      "jumlah_baris": int,
      "catatan": [str],
    }
"""

import re
import unicodedata

from apps.sdm import katalog

VERSI_PARSER = "v1"
MAKS_KANDIDAT = 2000
PANJANG_NAMA_MAKS = 200

RE_NOMOR_URUT = re.compile(r"^\s*\d{1,4}\s*[.):\-]?\s+(?=\S)")
RE_PEMISAH_KOLOM = re.compile(r"\t|\s*\|\s*|\s{2,}")
# Gelar dokter sebagai kata utuh: dr / dr. / drg / drg. (huruf apa pun).
RE_GELAR_DR = re.compile(r"(?<![A-Za-z])(drg|dr)\s*\.?(?![A-Za-z])", re.IGNORECASE)
# Gelar spesialis: "Sp.PD", "SP. PD-KGEH", "Sp.B(K)Onk", atau "SpOG" (tanpa titik hanya bila "Sp" diikuti
# huruf besar, agar kata seperti "Spesialis" tidak terbaca sebagai gelar).
RE_GELAR_SP = re.compile(
    r"(?<![A-Za-z])(?:[Ss][Pp]\s*\.\s*|Sp(?=[A-Z]))([A-Za-z][A-Za-z.\-]*(?:\s*\(\s*K\s*\)[A-Za-z.]*)?)"
)
BULAN = {
    "januari", "februari", "pebruari", "maret", "april", "mei", "juni", "juli", "agustus",
    "september", "oktober", "november", "nopember", "desember",
}  # fmt: skip
RE_TIDAK_AKTIF = re.compile(r"\b(tidak\s+aktif|non[\s\-]?aktif|resign|pensiun|cuti\s+panjang)\b", re.IGNORECASE)
RE_STATUS_AKTIF = re.compile(r"\b(?:tidak\s+aktif|non[\s\-]?aktif|aktif)\b\.?", re.IGNORECASE)


def _rapikan(teks):
    teks = unicodedata.normalize("NFKC", teks or "")
    return re.sub(r"[  ]+", " ", teks).strip()


def _kode_gelar(mentah):
    """Segmen pertama kode gelar spesialis dalam huruf besar: "PD-KGEH" -> "PD", "An.TI" -> "AN"."""
    return re.split(r"[\s.\-(,/]", mentah.strip(), maxsplit=1)[0].upper()


def _gelar_spesialis(teks):
    """[(teks gelar, kode)] untuk semua gelar Sp. pada teks."""
    return [(f"Sp.{m.group(1).rstrip('.,')}", _kode_gelar(m.group(1))) for m in RE_GELAR_SP.finditer(teks)]


def _cari_kata_kunci(teks):
    """Spesialisasi resmi + dokter umum yang disebut sebagai kata utuh di `teks` (frasa terpanjang dulu)."""
    sisa = f" {teks.lower()} "
    ditemukan = []
    for frasa, kode in katalog.KATA_KUNCI_SPESIALISASI:
        pola = re.compile(rf"(?<![a-z]){re.escape(frasa)}(?![a-z])")
        if pola.search(sisa):
            ditemukan.append(kode)
            sisa = pola.sub(" ", sisa)
    umum = any(re.search(rf"(?<![a-z]){frasa}(?![a-z])", sisa) for frasa in katalog.KATA_KUNCI_DOKTER_UMUM)
    return ditemukan, umum


def _awal_kata_kunci_di_ujung(teks):
    """Indeks awal kata kunci keterangan (spesialisasi/umum/status) yang menutup teks, atau None."""
    frasa = [f for f, _ in katalog.KATA_KUNCI_SPESIALISASI] + list(katalog.KATA_KUNCI_DOKTER_UMUM)
    frasa += ["spesialis", "dokter", "tidak aktif", "non aktif", "nonaktif", "non-aktif", "aktif"]
    pola = "|".join(re.escape(f) for f in sorted(frasa, key=len, reverse=True))
    cocok = re.search(rf"(?:[\s,;:\-]+(?:{pola}))+\s*\.?\s*$", teks, re.IGNORECASE)
    return cocok.start() if cocok else None


def _pisah_nama_keterangan(baris):
    """(nama, keterangan) dari satu baris tanpa nomor urut."""
    kolom = [k.strip() for k in RE_PEMISAH_KOLOM.split(baris) if k and k.strip()]
    if len(kolom) > 1:
        indeks = next(
            (i for i, k in enumerate(kolom) if RE_GELAR_DR.search(k) or RE_GELAR_SP.search(k)),
            next((i for i, k in enumerate(kolom) if sum(ch.isalpha() for ch in k) >= 3), 0),
        )
        nama = kolom[indeks]
        keterangan = " ".join(kolom[:indeks] + kolom[indeks + 1 :])
    else:
        nama, keterangan = baris, ""

    # Kolom yang menempel (teks OCR satu spasi): potong di token pertama yang memuat angka
    # (mis. nomor SIP, tanggal) dan kata kunci keterangan di ujung (mis. "Umum", "Aktif").
    token = nama.split(" ")
    for i, t in enumerate(token):
        if i > 0 and any(ch.isdigit() for ch in t):
            keterangan = " ".join([*token[i:], keterangan]).strip()
            nama = " ".join(token[:i])
            break
    akhir_gelar = max((m.end() for m in RE_GELAR_SP.finditer(nama)), default=0)
    awal = _awal_kata_kunci_di_ujung(nama[akhir_gelar:])
    if awal is not None and awal + akhir_gelar > 0:
        keterangan = f"{nama[akhir_gelar + awal :].strip(' ,;:-')} {keterangan}".strip()
        nama = nama[: akhir_gelar + awal]
    return nama.strip(" ,;:-|"), keterangan


def _huruf_nama(nama):
    """Jumlah huruf nama setelah gelar dibuang (untuk menyaring baris yang bukan nama)."""
    tanpa = RE_GELAR_SP.sub(" ", RE_GELAR_DR.sub(" ", nama))
    return sum(ch.isalpha() for ch in tanpa)


def _klasifikasi(nama, keterangan, catatan):
    """Saran (kategori, spesialisasi, spesialisasi_lainnya, gelar). Tidak pernah menebak."""
    gelar_dr = [m.group(1) for m in RE_GELAR_DR.finditer(nama)]
    sp = _gelar_spesialis(nama) or _gelar_spesialis(keterangan)
    gelar = [f"{g}." for g in gelar_dr] + [teks for teks, _ in sp]
    kata_kunci, kata_umum = _cari_kata_kunci(keterangan)

    if sp:
        resmi = {katalog.GELAR_SPESIALISASI_RESMI[k] for _, k in sp if k in katalog.GELAR_SPESIALISASI_RESMI}
        lain = {katalog.GELAR_SPESIALISASI_LAIN[k] for _, k in sp if k in katalog.GELAR_SPESIALISASI_LAIN}
        tak_dikenal = [t for t, k in sp if k not in katalog.GELAR_SPESIALISASI_RESMI and k not in katalog.GELAR_SPESIALISASI_LAIN]
        if tak_dikenal:
            catatan.append(f"Gelar spesialis tidak dikenali: {', '.join(tak_dikenal)}. Pilih kategori dan spesialisasi.")
            return katalog.BELUM_TERKLASIFIKASI, "", "", gelar
        if len(resmi) + len(lain) > 1:
            catatan.append("Lebih dari satu spesialisasi terdeteksi pada baris ini. Pilih spesialisasi yang benar.")
            return katalog.BELUM_TERKLASIFIKASI, "", "", gelar
        if kata_kunci and (not resmi or set(kata_kunci) != resmi):
            catatan.append("Gelar spesialis tidak sesuai dengan kolom keterangan. Periksa dokumen asli.")
            return katalog.BELUM_TERKLASIFIKASI, "", "", gelar
        if resmi:
            return katalog.DOKTER_SPESIALIS, resmi.pop(), "", gelar
        return katalog.DOKTER_SPESIALIS, katalog.SPESIALISASI_LAINNYA, lain.pop(), gelar

    if len(set(kata_kunci)) > 1 or (kata_kunci and kata_umum):
        catatan.append("Kolom keterangan menyebut lebih dari satu kategori. Pilih kategori yang benar.")
        return katalog.BELUM_TERKLASIFIKASI, "", "", gelar
    if kata_kunci:
        catatan.append("Spesialisasi disarankan dari kolom keterangan (tanpa gelar Sp.). Periksa dokumen asli.")
        return katalog.DOKTER_SPESIALIS, kata_kunci[0], "", gelar

    medis = [g for g in gelar_dr if g == "dr"]
    gigi = [g for g in gelar_dr if g.lower() == "drg"]
    if gigi and not medis:
        if kata_umum:
            catatan.append("Gelar drg. dengan keterangan 'umum'. Pilih kategori yang benar.")
            return katalog.BELUM_TERKLASIFIKASI, "", "", gelar
        return katalog.DOKTER_LAINNYA, "", "", gelar
    if medis:
        return katalog.DOKTER_UMUM, "", "", gelar
    if kata_umum:
        catatan.append("Kategori disarankan dari kolom keterangan (tanpa gelar dr.). Periksa dokumen asli.")
        return katalog.DOKTER_UMUM, "", "", gelar
    if gelar_dr:
        catatan.append("Gelar 'Dr' berhuruf besar dapat berarti doktor (S3) atau dokter. Pilih kategori.")
        return katalog.BELUM_TERKLASIFIKASI, "", "", gelar
    catatan.append("Tidak ada gelar dokter pada baris ini. Periksa apakah baris ini memang dokter.")
    return katalog.BELUM_TERKLASIFIKASI, "", "", gelar


def klasifikasi_dokter(nama, keterangan=""):
    """Saran klasifikasi satu dokter dari gelar pada nama (mis. hasil baca SIP): dict kategori/spesialisasi/catatan.

    Aturan sama dengan baris daftar dokter: "dr." tanpa "Sp." -> dokter umum; "Sp.PD" -> penyakit dalam; "drg." ->
    dokter lainnya; gelar tidak dikenal / bertentangan -> BELUM_TERKLASIFIKASI (tidak menebak).
    """
    catatan = []
    nama = _rapikan(nama)
    kategori, spesialisasi, lainnya, gelar = _klasifikasi(nama, _rapikan(keterangan), catatan)
    return {"kategori": kategori, "spesialisasi": spesialisasi, "spesialisasi_lainnya": lainnya, "gelar": gelar,
            "catatan": catatan}


def parse_baris(teks_baris):
    """Kandidat dari satu baris, atau None bila baris bukan baris dokter."""
    baris = _rapikan(teks_baris)
    if not baris:
        return None
    bernomor = RE_NOMOR_URUT.match(baris)
    isi = baris[bernomor.end() :] if bernomor else baris
    bergelar = bool(RE_GELAR_DR.search(isi) or RE_GELAR_SP.search(isi))
    if not (bergelar or bernomor):
        return None

    nama, keterangan = _pisah_nama_keterangan(isi)
    nama = nama[:PANJANG_NAMA_MAKS].strip()
    if _huruf_nama(nama) < 3:
        return None
    if not bergelar:
        # Baris bernomor tanpa gelar: minimal dua kata dan bukan tanggal ("12 Januari 2026").
        kata = re.findall(r"[^\W\d_]+", nama)
        if len(kata) < 2 or kata[0].lower() in BULAN:
            return None
    catatan = []
    kategori, spesialisasi, spesialisasi_lainnya, gelar = _klasifikasi(nama, keterangan, catatan)
    status_aktif = not RE_TIDAK_AKTIF.search(isi)
    if not status_aktif:
        catatan.append("Baris menyebut status tidak aktif. Periksa dokumen asli.")
    return {
        "teks_baris": baris[:500],
        "nama": nama,
        "gelar": gelar,
        "kategori": kategori,
        "spesialisasi": spesialisasi,
        "spesialisasi_lainnya": spesialisasi_lainnya,
        "status_aktif": status_aktif,
        "catatan": catatan,
    }


def parse_daftar_dokter(teks):
    baris_teks = (teks or "").splitlines()
    dokter, catatan = [], []
    for nomor, baris in enumerate(baris_teks, start=1):
        kandidat = parse_baris(baris)
        if kandidat is None:
            continue
        if len(dokter) >= MAKS_KANDIDAT:
            catatan.append(f"Baris dokter melebihi {MAKS_KANDIDAT}; sisanya tidak dibaca. Tambahkan secara manual.")
            break
        dokter.append({"nomor_baris": nomor, **kandidat})
    if not dokter:
        catatan.append("Tidak ada baris dokter yang dikenali. Tambahkan dokter secara manual dari dokumen asli.")
    return {"dokter": dokter, "jumlah_baris": len(baris_teks), "catatan": catatan}
