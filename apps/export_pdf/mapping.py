"""Mapping overlay PDF resmi (Tahap 8): SATU-SATUNYA tempat koordinat isian formulir.

Template: templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf (4 halaman A4, 595 x 842 pt,
tanpa AcroForm). Modul ini hanya data (tanpa Django ORM, request, atau rendering); overlay.py membaca
mapping ini, snapshot.py menentukan nilai yang ditulis. View/template tidak memuat koordinat.

Satuan & sistem koordinat
    point PDF (1/72 inci), titik asal KIRI-BAWAH halaman (sama dengan PDF/reportlab).
    `y` pada Teks/Tanda = garis tengah VERTIKAL isian (bukan baseline), sehingga teks yang
    diperkecil tetap berada di tengah baris.

Asal angka
    Diukur dari teks dan garis tabel template resmi (posisi ":" dan label pilihan, garis kolom),
    lalu dicek visual pada render halaman. Tengah baris = (atas + bawah teks label) / 2 pada template.
    Test apps/export_pdf/tests/test_mapping.py memastikan setiap tanda pilihan berada tepat di kiri
    label pilihan yang benar pada template (label dibaca ulang dari PDF resmi), sehingga koordinat
    tidak dapat bergeser diam-diam.

Kolom tabel (pt, dari garis vertikal template):
    No 72,0-101,9 | Kategori 101,9-227,4 | Pemantauan 227,4-413,3 | Bobot 413,3-468,3 | Nilai 468,3-523,7
    Pada baris pilihan: ":" di x 229,7-232,6, label pilihan mulai x 254,0 (identitas: 245,2).

Jenis rendering
    Teks        satu baris; diperkecil sampai `ukuran_min`, lalu dipotong dengan "..." + peringatan
    Multibaris  dibungkus ke beberapa baris (`y_baris`); diperkecil, lalu dipotong + peringatan
    Teks(jenis=ANGKA)  angka di kolom nilai (rata tengah)
    Pilihan     tanda centang (vektor, tanpa font) di kiri label pilihan terpilih; label pilihan lain
                pada template TIDAK dihapus/ditutup; `nilai` = sel kolom "Nilai" butir tersebut
    Area        area yang DIKOSONGKAN (tanda tangan manual): tidak boleh ada isian di dalamnya

Butir yang terpotong pergantian halaman (Orthopedi dan traumatology: hal. 1-2; Koran dan/atau majalah:
hal. 3-4): tanda tetap di baris pilihan masing-masing; nilai ditulis di potongan sel pertama.
"""

from dataclasses import dataclass

VERSI_MAPPING = "2026-10-30.1"

LEBAR_HALAMAN = 595.0
TINGGI_HALAMAN = 842.0
JUMLAH_HALAMAN = 4

TEKS = "teks"
MULTIBARIS = "multibaris"
ANGKA = "angka"
TANDA = "tanda"
PILIHAN = "pilihan"

KIRI = "kiri"
TENGAH = "tengah"
KANAN = "kanan"

# --- kolom (pt) --------------------------------------------------------------------------------
X_ISIAN = 237.0  # isian identitas: setelah ":" (x1 232,6)
LEBAR_ISIAN = 283.0  # s.d. 3 pt sebelum garis kanan tabel (523,7)
X_TANDA_IDENTITAS = 239.0  # tengah tanda: antara ":" (x1 232,6) dan label pilihan (x0 245,2)
X_TANDA_TABEL = 245.0  # tengah tanda: antara ":" (x1 232,6) dan label pilihan (x0 254,0)
X_KETERANGAN_TABEL = 300.0  # keterangan di baris pilihan terpilih (kolom Pemantauan, sebelum 413,3)
LEBAR_KETERANGAN_TABEL = 110.0
X_NILAI = 468.3  # kolom "Nilai" / "Nilai Akhir"
LEBAR_NILAI = 55.4
X_TOTAL_NILAI = 227.4  # kolom "Total Nilai (r)" tabel penilaian akhir
LEBAR_TOTAL_NILAI = 185.9
UKURAN_TANDA = 6.5


@dataclass(frozen=True)
class Teks:
    halaman: int
    x: float  # tepi kiri area
    y: float  # garis tengah vertikal
    lebar: float
    ukuran: float = 8.5
    ukuran_min: float = 6.0
    rata: str = KIRI
    jenis: str = TEKS
    tebal: bool = False

    @property
    def kotak(self):
        """(x0, y0, x1, y1) area yang mungkin terisi (untuk pemeriksaan tumpang tindih)."""
        return (self.x, self.y - self.ukuran / 2, self.x + self.lebar, self.y + self.ukuran / 2)


@dataclass(frozen=True)
class Multibaris:
    halaman: int
    x: float
    y_baris: tuple  # garis tengah tiap baris, dari atas ke bawah
    lebar: float
    ukuran: float = 8.5
    ukuran_min: float = 6.0
    jenis: str = MULTIBARIS

    @property
    def kotak(self):
        return (self.x, min(self.y_baris) - self.ukuran / 2, self.x + self.lebar, max(self.y_baris) + self.ukuran / 2)


@dataclass(frozen=True)
class Tanda:
    halaman: int
    x: float  # tengah tanda
    y: float  # tengah tanda
    ukuran: float = UKURAN_TANDA
    jenis: str = TANDA

    @property
    def kotak(self):
        r = self.ukuran / 2 + 0.5
        return (self.x - r, self.y - r, self.x + r, self.y + r)


@dataclass(frozen=True)
class Pilihan:
    opsi: dict  # kode pilihan -> Tanda
    nilai: Teks | None = None  # sel kolom "Nilai"
    keterangan_x: float | None = None  # keterangan opsional pada baris pilihan terpilih
    keterangan_lebar: float = LEBAR_KETERANGAN_TABEL
    jenis: str = PILIHAN

    @property
    def elemen(self):
        return (*self.opsi.values(), *((self.nilai,) if self.nilai else ()))


@dataclass(frozen=True)
class Area:
    halaman: int
    x0: float
    y0: float
    x1: float
    y1: float
    label: str = ""

    @property
    def kotak(self):
        return (self.x0, self.y0, self.x1, self.y1)


# --- pembentuk -----------------------------------------------------------------------------------


def _isian(halaman, y):
    return Teks(halaman, X_ISIAN, y, LEBAR_ISIAN)


def _identitas_pilihan(**opsi):
    """Pilihan identitas (Jenis / Status Kepemilikan): kode=(halaman, y)."""
    return Pilihan({kode: Tanda(h, X_TANDA_IDENTITAS, y) for kode, (h, y) in opsi.items()})


def _legalitas(y):
    # ":" x 415,6-418,0; label "Ya" x0 441,7; label "Tidak" x0 494,5 (halaman 1).
    return Pilihan({"YA": Tanda(1, 434.5, y), "TIDAK": Tanda(1, 487.5, y)})


def _sel_nilai(halaman, y, *, x=X_NILAI, lebar=LEBAR_NILAI):
    return Teks(halaman, x, y, lebar, ukuran=9.0, ukuran_min=7.0, rata=TENGAH, jenis=ANGKA, tebal=True)


def _tabel(*opsi, keterangan_x=None):
    """Butir tabel B/C/D: opsi = (kode, halaman, y tengah label pilihan), urut sesuai formulir.

    Sel "Nilai" butir = tengah rata-rata baris pilihannya; bila butir terpotong pergantian halaman,
    nilai ditulis di potongan sel pertama (baris pilihan pertama).
    """
    halaman = {h for _, h, _ in opsi}
    if len(halaman) == 1:
        nilai = _sel_nilai(opsi[0][1], round(sum(y for _, _, y in opsi) / len(opsi), 2))
    else:
        nilai = _sel_nilai(opsi[0][1], opsi[0][2])
    return Pilihan({kode: Tanda(h, X_TANDA_TABEL, y) for kode, h, y in opsi}, nilai=nilai, keterangan_x=keterangan_x)


# --- Halaman 1: Identitas PLKK, Identitas Pemilik, A. Aspek Legalitas -----------------------------

IDENTITAS = {
    "identitas.nama": _isian(1, 718.05),
    "identitas.alamat": Multibaris(1, X_ISIAN, (707.95, 696.55), LEBAR_ISIAN, ukuran=8.5, ukuran_min=6.0),
    "identitas.kode_pos": _isian(1, 685.15),
    "identitas.nomor_telepon": _isian(1, 673.75),
    "identitas.email": _isian(1, 662.35),
    "identitas.npwp": _isian(1, 650.95),
    "identitas.jenis": _identitas_pilihan(RUMAH_SAKIT_UMUM=(1, 639.5), RUMAH_SAKIT_KHUSUS=(1, 628.1)),
    "identitas.status_kepemilikan": _identitas_pilihan(
        PEMERINTAH_PUSAT=(1, 616.7), PEMERINTAH_DAERAH=(1, 605.25), SWASTA=(1, 593.85)
    ),
    "identitas.nama_dokter_penanggung_jawab": _isian(1, 582.45),
    "identitas.nomor_telepon_dokter_penanggung_jawab": _isian(1, 566.35),
    "pemilik.nama_pemilik_pimpinan": _isian(1, 527.45),
    "pemilik.nomor_telepon": _isian(1, 516.05),
    "pemilik.email": _isian(1, 504.65),
}

LEGALITAS = {
    "legalitas.izin_operasional": _legalitas(467.05),
    "legalitas.surat_izin_praktik": _legalitas(453.6),
    "legalitas.npwp": _legalitas(440.15),
    "legalitas.peserta_bpjs_ketenagakerjaan": _legalitas(426.75),
    "legalitas.dokter_penanggung_jawab_bpjs_ketenagakerjaan": _legalitas(413.35),
    "legalitas.jenis_rumah_sakit_umum_atau_khusus": _legalitas(399.95),
    "legalitas.layanan_rehabilitasi_medik_dasar": _legalitas(381.15),
    "legalitas.tenaga_fisioterapis_atau_terapis_okupasi": _legalitas(363.65),
}

# --- B. SDM (hal. 1-2), C. Sarana dan Prasarana (hal. 2-4), D. Aspek Lainnya (hal. 4) -------------
# Kode pilihan: dokter umum "1_5"/"LEBIH_6"; spesialis "TIDAK"/"ADA"; butir manual SDM, Sarpras, dan
# Aspek Lainnya = kode jawaban tersimpan (katalog Tahap 4-6).

TABEL = {
    "sdm.jumlah_dokter_umum": _tabel(("1_5", 1, 306.6), ("LEBIH_6", 1, 295.2), keterangan_x=X_KETERANGAN_TABEL),
    "sdm.spesialis.PENYAKIT_DALAM": _tabel(("TIDAK", 1, 272.4), ("ADA", 1, 261.0)),
    "sdm.spesialis.BEDAH": _tabel(("TIDAK", 1, 249.6), ("ADA", 1, 238.2)),
    "sdm.spesialis.MATA": _tabel(("TIDAK", 1, 226.8), ("ADA", 1, 215.4)),
    "sdm.spesialis.THT_KL": _tabel(("TIDAK", 1, 201.9), ("ADA", 1, 185.8)),
    "sdm.spesialis.SARAF": _tabel(("TIDAK", 1, 171.1), ("ADA", 1, 159.7)),
    "sdm.spesialis.JANTUNG_PEMBULUH_DARAH": _tabel(("TIDAK", 1, 148.2), ("ADA", 1, 136.8)),
    "sdm.spesialis.KEDOKTERAN_JIWA": _tabel(("TIDAK", 1, 125.4), ("ADA", 1, 114.0)),
    "sdm.spesialis.PARU": _tabel(("TIDAK", 1, 102.6), ("ADA", 1, 91.2)),
    "sdm.spesialis.ORTHOPEDI_TRAUMATOLOGI": _tabel(("TIDAK", 1, 79.8), ("ADA", 2, 764.3)),
    "sdm.spesialis.UROLOGI": _tabel(("TIDAK", 2, 752.9), ("ADA", 2, 741.5)),
    "sdm.spesialis.BEDAH_SARAF": _tabel(("TIDAK", 2, 730.1), ("ADA", 2, 718.7)),
    "sdm.spesialis.BEDAH_THORAX_KARDIAK_VASKULER": _tabel(("TIDAK", 2, 707.3), ("ADA", 2, 695.9)),
    "sdm.spesialis.BEDAH_MULUT": _tabel(("TIDAK", 2, 684.5), ("ADA", 2, 673.1)),
    "sdm.spesialis.ANASTESI": _tabel(("TIDAK", 2, 661.7), ("ADA", 2, 650.2)),
    "sdm.spesialis.KEDOKTERAN_FISIK_REHABILITASI": _tabel(("TIDAK", 2, 638.8), ("ADA", 2, 627.4)),
    "sdm.spesialis.RADIOLOGI": _tabel(("TIDAK", 2, 616.0), ("ADA", 2, 604.6)),
    "sdm.spesialis.GIZI_KLINIK": _tabel(("TIDAK", 2, 593.2), ("ADA", 2, 581.8)),
    "sdm.apoteker": _tabel(("TIDAK", 2, 569.0), ("YA", 2, 555.6)),
    "sdm.perawat": _tabel(("TIDAK", 2, 542.2), ("YA", 2, 528.8)),
    "sdm.perawat_rehabilitasi_medik": _tabel(("TIDAK", 2, 516.7), ("YA", 2, 505.3)),
    "sdm.fisioterapis": _tabel(("TIDAK", 2, 493.9), ("YA", 2, 482.5)),
    "sdm.terapis_okupasi": _tabel(("TIDAK", 2, 471.1), ("YA", 2, 459.6)),
    "sdm.dokter_ruang_gawat_darurat": _tabel(("TIDAK", 2, 448.9), ("YA", 2, 437.5)),
    "sdm.tenaga_administrasi": _tabel(("TIDAK", 2, 414.7), ("YA", 2, 403.3)),
    "sdm.tenaga_keamanan": _tabel(("TIDAK", 2, 391.9), ("YA", 2, 380.5)),
    "sdm.tenaga_kebersihan": _tabel(("TIDAK", 2, 369.0), ("YA", 2, 357.6)),
    "sdm.sertifikasi_hiperkes": _tabel(("TIDAK", 2, 334.8), ("YA", 2, 323.4)),
    "sdm.sertifikasi_ak3": _tabel(("TIDAK", 2, 312.0), ("YA", 2, 300.6)),
    "sdm.sertifikasi_acls": _tabel(("TIDAK", 2, 289.2), ("YA", 2, 277.8)),
    "sdm.sertifikasi_atls": _tabel(("TIDAK", 2, 266.4), ("YA", 2, 255.0)),
    "sdm.sertifikasi_btls": _tabel(("TIDAK", 2, 243.5), ("YA", 2, 232.1)),
    "sarpras.kepemilikan": _tabel(("SEWA_PINJAM_PAKAI", 2, 163.7), ("MILIK", 2, 152.3)),
    "sarpras.berada_di_jalan_utama": _tabel(("TIDAK", 2, 140.9), ("YA", 2, 129.5)),
    "sarpras.akses_jalan": _tabel(("SATU_ARAH", 2, 118.0), ("DUA_ARAH", 2, 106.6)),
    "sarpras.dilewati_kendaraan_umum": _tabel(("TIDAK", 2, 95.2), ("YA", 2, 83.8)),
    "sarpras.tempat_parkir": _tabel(("TIDAK_ADA", 3, 764.3), ("RODA_DUA", 3, 752.9), ("RODA_EMPAT", 3, 741.5), ("RODA_DUA_DAN_EMPAT", 3, 730.1)),
    "sarpras.sarana_air_bersih": _tabel(("TIDAK", 3, 718.7), ("YA", 3, 707.3)),
    "sarpras.genset": _tabel(("TIDAK", 3, 695.9), ("YA", 3, 684.5)),
    "sarpras.dokumen_sppl": _tabel(("TIDAK", 3, 673.1), ("YA", 3, 661.7)),
    "sarpras.ruang_tunggu": _tabel(("TIDAK", 3, 638.8), ("YA", 3, 627.4)),
    "sarpras.ruang_pendaftaran": _tabel(("TIDAK", 3, 616.0), ("YA", 3, 604.6)),
    "sarpras.ruang_pemeriksaan": _tabel(("TIDAK", 3, 593.2), ("YA", 3, 581.8)),
    "sarpras.ruang_gawat_darurat": _tabel(("TIDAK", 3, 570.4), ("YA", 3, 559.0)),
    "sarpras.ruang_rawat_jalan": _tabel(("TIDAK", 3, 547.6), ("YA", 3, 536.2)),
    "sarpras.ruang_rawat_inap": _tabel(("TIDAK", 3, 524.7), ("YA", 3, 513.3)),
    "sarpras.ruang_operasi": _tabel(("TIDAK", 3, 501.9), ("YA", 3, 490.5)),
    "sarpras.ruang_rawat_intensif": _tabel(("TIDAK", 3, 479.1), ("YA", 3, 467.7)),
    "sarpras.ruang_radiologi": _tabel(("TIDAK", 3, 456.3), ("YA", 3, 444.9)),
    "sarpras.ruang_laboratorium": _tabel(("TIDAK", 3, 433.5), ("YA", 3, 422.1)),
    "sarpras.ruang_apotek_farmasi": _tabel(("TIDAK", 3, 410.7), ("YA", 3, 399.2)),
    "sarpras.ruang_rehabilitasi_medik": _tabel(("TIDAK", 3, 387.8), ("YA", 3, 376.4)),
    "sarpras.ruang_pengelolaan_limbah": _tabel(("TIDAK", 3, 365.0), ("YA", 3, 353.6)),
    "sarpras.kamar_jenazah": _tabel(("TIDAK", 3, 342.2), ("YA", 3, 330.8)),
    "sarpras.ruang_administrasi_manajemen": _tabel(("TIDAK", 3, 319.4), ("YA", 3, 308.0)),
    "sarpras.ruang_rekam_medis": _tabel(("TIDAK", 3, 296.6), ("YA", 3, 285.2)),
    "sarpras.toilet_pasien": _tabel(("TIDAK", 3, 273.7), ("YA", 3, 262.3)),
    "sarpras.kantin": _tabel(("TIDAK", 3, 250.9), ("YA", 3, 239.5)),
    "sarpras.ruang_ibadah": _tabel(("TIDAK", 3, 228.1), ("YA", 3, 216.7)),
    "sarpras.dispenser_air_mineral": _tabel(("TIDAK", 3, 193.9), ("YA", 3, 182.5)),
    "sarpras.pendingin_ruangan": _tabel(("TIDAK", 3, 171.1), ("YA", 3, 159.7)),
    "sarpras.tempat_sampah_medis": _tabel(("TIDAK", 3, 148.2), ("YA", 3, 136.8)),
    "sarpras.tempat_sampah_non_medis": _tabel(("TIDAK", 3, 125.4), ("YA", 3, 114.0)),
    "sarpras.televisi": _tabel(("TIDAK", 3, 102.6), ("YA", 3, 91.2)),
    "sarpras.koran_majalah": _tabel(("TIDAK", 3, 79.8), ("YA", 4, 764.3)),
    "sarpras.sistem_antrian": _tabel(("TIDAK", 4, 752.9), ("YA", 4, 741.5)),
    "sarpras.sistem_kepuasan_pelayanan": _tabel(("TIDAK", 4, 730.1), ("YA", 4, 718.7)),
    "sarpras.jaringan_internet_wifi": _tabel(("TIDAK", 4, 707.3), ("YA", 4, 695.9)),
    "sarpras.ambulans": _tabel(("TIDAK", 4, 673.1), ("YA", 4, 661.7)),
    "sarpras.instalasi_gas_medik": _tabel(("TIDAK", 4, 650.2), ("YA", 4, 638.8)),
    "sarpras.apar": _tabel(("TIDAK", 4, 627.4), ("YA", 4, 616.0)),
    "sarpras.homecare": _tabel(("TIDAK", 4, 593.2), ("YA", 4, 581.8)),
    "sarpras.telemedicine": _tabel(("TIDAK", 4, 570.4), ("YA", 4, 559.0)),
    "sarpras.pendaftaran_antrian_daring": _tabel(("TIDAK", 4, 547.6), ("YA", 4, 536.2)),
    "lainnya.standar_pelayanan": _tabel(("TIDAK", 4, 490.5), ("YA", 4, 479.1)),
    "lainnya.prosedur_administrasi_pelaporan": _tabel(("TIDAK", 4, 467.7), ("YA", 4, 456.3)),
    "lainnya.kesediaan_aplikasi_plkk": _tabel(("TIDAK", 4, 444.9), ("YA", 4, 433.5)),
    "lainnya.kesediaan_logo_media_informasi": _tabel(("TIDAK", 4, 422.1), ("YA", 4, 410.7)),
}

# --- Nilai Aspek (a)/(b)/(c) dan tabel penilaian akhir (hal. 2 dan 4) -----------------------------

NILAI = {
    "nilai.a": _sel_nilai(2, 220.75),  # baris "Nilai Aspek (a)"
    "nilai.b": _sel_nilai(4, 524.75),  # baris "Nilai Aspek (b)"
    "nilai.c": _sel_nilai(4, 399.25),  # baris "Nilai Aspek (c)"
    # Tabel (p)-(t): kolom "Total Nilai (r)" = nilai aspek, kolom "Nilai Akhir (t)" = (r) x (s).
    "akhir.total_nilai.a": _sel_nilai(4, 353.6, x=X_TOTAL_NILAI, lebar=LEBAR_TOTAL_NILAI),
    "akhir.total_nilai.b": _sel_nilai(4, 342.2, x=X_TOTAL_NILAI, lebar=LEBAR_TOTAL_NILAI),
    "akhir.total_nilai.c": _sel_nilai(4, 330.8, x=X_TOTAL_NILAI, lebar=LEBAR_TOTAL_NILAI),
    "akhir.nilai_akhir.a": _sel_nilai(4, 353.6),
    "akhir.nilai_akhir.b": _sel_nilai(4, 342.2),
    "akhir.nilai_akhir.c": _sel_nilai(4, 330.8),
    "akhir.total_nilai_akhir": _sel_nilai(4, 319.35),
    "akhir.nilai_kredensial": _sel_nilai(4, 296.55),  # "Nilai Kredensial = (Total Nilai Akhir/319) * 100%"
    # Tabel kriteria: tanda di kiri huruf kategori (x0 317,0).
    "akhir.kategori": Pilihan({"A": Tanda(4, 309.5, 262.35), "B": Tanda(4, 309.5, 250.95), "C": Tanda(4, 309.5, 239.55)}),
}

MAPPING = {**IDENTITAS, **LEGALITAS, **TABEL, **NILAI}

# --- Area yang sengaja DIKOSONGKAN ------------------------------------------------------------------
# Blok tanda tangan halaman 4: "(Nama Kab/Kota, tanggal)", "Tim Penilai", "Menyetujui,", "(Nama Tim
# Penilai)", "Jabatan", "(Nama Kepala Kantor Cabang)", "Kepala" (teks template y 132,8-220,5).
# Diisi tangan setelah dicetak; tidak ada tanda tangan/nama/tanggal yang ditulis sistem.
AREA_TANDA_TANGAN = (Area(4, 72.0, 120.0, 523.7, 230.0, "Tanda tangan Tim Penilai & Kepala Kantor Cabang (manual)"),)

# --- Catatan kendali dokumen di margin bawah (di luar tabel formulir) -------------------------------
# Kode faskes, periode, versi export, waktu dibuat, dan nomor halaman: agar cetakan/scan bertanda tangan
# dapat dicocokkan dengan versi export-nya. Margin bawah template kosong (konten terbawah y = 74).
FOOTER = tuple(Teks(h, 72.0, 40.0, 451.7, ukuran=6.5, ukuran_min=5.0) for h in range(1, JUMLAH_HALAMAN + 1))


def semua_elemen():
    """(kunci, elemen dasar) untuk semua isian yang mungkin ditulis (dipakai validasi mapping)."""
    for kunci, item in MAPPING.items():
        if isinstance(item, Pilihan):
            for kode, tanda in item.opsi.items():
                yield f"{kunci}[{kode}]", tanda
            if item.nilai is not None:
                yield f"{kunci}.nilai", item.nilai
        else:
            yield kunci, item
    for nomor, teks in enumerate(FOOTER, start=1):
        yield f"footer.{nomor}", teks

# Pengesahan RS: anchor Tm pada template immutable, dan kotak cetak (point PDF).
# Hanya placeholder administratif diganti; ruang tanda tangan y=158..198 tetap kosong.
PENGESAHAN_ANCHOR = {
    "lokasi": (75, 3932.9114), "tim": (91, 4034.9114),
    "jabatan": (120, 4051.9114), "kepala": (517, 4034.9114),
    "jabatan_kepala": (573, 4051.9114),
}
PENGESAHAN_KOLOM = {"tim": (72, 153, 188, 98), "kepala": (343, 153, 180, 98),
                     "lokasi": (72, 231, 188, 18)}
