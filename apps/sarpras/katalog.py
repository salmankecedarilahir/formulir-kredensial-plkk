"""Katalog Aspek Sarana dan Prasarana (bagian "C. ASPEK SARANA DAN PRASARANA" formulir resmi).

SATU-SATUNYA sumber definisi butir, pilihan, dan nilai Sarpras. Modul Python murni (tanpa
Django ORM) agar dipakai model, form, aturan nilai (apps/scoring/sarpras.py), dan template
tanpa angka yang tersebar. Urutan kelompok, butir, dan pilihan = urutan pada PDF resmi
(templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf, halaman 2-4).

Angka pada kolom "Bobot" formulir adalah nilai pilihan tersebut (kolom "Nilai" kosong untuk
diisi), sama seperti bagian SDM pada Tahap 4. Nilai Aspek (b) = jumlah nilai pilihan terpilih.

Redaksi:
  - `label_pdf` = teks persis pada formulir (spasi baris dirapikan), dipakai test pembanding PDF.
  - `label`     = teks di UI. Sama dengan `label_pdf`, kecuali salah ketik yang jelas pada
                  formulir ditulis benar di UI (keputusan yang sama dengan Tahap 4):
                  "kendaran" -> "kendaraan", "adminitrasi" -> "administrasi",
                  "kepuasaan" -> "kepuasan". Template PDF resmi tidak diubah.
"""

from dataclasses import dataclass

BELUM_DIJAWAB = "BELUM_DIJAWAB"
LABEL_BELUM_DIJAWAB = "Belum dijawab"

# Kode pilihan yang dipakai lebih dari satu butir.
TIDAK = "TIDAK"
YA = "YA"


@dataclass(frozen=True)
class Pilihan:
    kode: str  # nilai yang disimpan di database
    label: str  # redaksi formulir
    nilai: int | None  # None = nilai belum dikonfirmasi (PERLU KONFIRMASI); tidak ada pada formulir saat ini


@dataclass(frozen=True)
class Butir:
    kode: str  # nama field pada AspekSarpras
    nomor: int  # nomor butir di dalam kelompoknya (sesuai formulir)
    label: str
    pilihan: tuple
    label_pdf: str = ""

    def __post_init__(self):
        if not self.label_pdf:
            object.__setattr__(self, "label_pdf", self.label)

    @property
    def kode_pilihan(self):
        return tuple(p.kode for p in self.pilihan)

    def ambil_pilihan(self, kode):
        """Pilihan dengan `kode`, atau None bila kode bukan pilihan butir ini."""
        return next((p for p in self.pilihan if p.kode == kode), None)

    @property
    def nilai_maks(self):
        return max(p.nilai for p in self.pilihan if p.nilai is not None)

    @property
    def nilai_min(self):
        return min(p.nilai for p in self.pilihan if p.nilai is not None)


@dataclass(frozen=True)
class Kelompok:
    kode: str
    label: str
    butir: tuple

    @property
    def nilai_maks(self):
        return sum(b.nilai_maks for b in self.butir)


def _tidak_ya(nilai_ya):
    """Pilihan "Tidak" (0) lalu "Ya" (nilai_ya), urutan sesuai formulir."""
    return (Pilihan(TIDAK, "Tidak", 0), Pilihan(YA, "Ya", nilai_ya))


def _ya_tidak(kode, nomor, label, nilai_ya, label_pdf=""):
    return Butir(kode, nomor, label, _tidak_ya(nilai_ya), label_pdf)


KELOMPOK = (
    Kelompok(
        "bangunan",
        "Bangunan",
        (
            Butir(
                "kepemilikan",
                1,
                "Kepemilikan",
                (Pilihan("SEWA_PINJAM_PAKAI", "Sewa/Pinjam Pakai", 0), Pilihan("MILIK", "Milik", 1)),
            ),
            _ya_tidak("berada_di_jalan_utama", 2, "Berada di jalan utama", 1),
            Butir("akses_jalan", 3, "Akses jalan", (Pilihan("SATU_ARAH", "Satu arah", 0), Pilihan("DUA_ARAH", "Dua arah", 1))),
            _ya_tidak("dilewati_kendaraan_umum", 4, "Dilewati kendaraan umum", 1, label_pdf="Dilewati kendaran umum"),
            Butir(
                "tempat_parkir",
                5,
                "Tempat parkir",
                (
                    Pilihan("TIDAK_ADA", "Tidak ada", 0),
                    Pilihan("RODA_DUA", "Ada untuk kendaraan roda dua", 1),
                    Pilihan("RODA_EMPAT", "Ada untuk kendaraan roda empat", 1),
                    Pilihan("RODA_DUA_DAN_EMPAT", "Ada untuk kendaraan roda dua dan empat", 2),
                ),
            ),
            _ya_tidak("sarana_air_bersih", 6, "Sarana air bersih", 1),
            _ya_tidak("genset", 7, "Genset", 2),
            _ya_tidak("dokumen_sppl", 8, "Dokumen Surat Pernyataan Pengelolaan Lingkungan (SPPL)", 1),
        ),
    ),
    Kelompok(
        "ruangan",
        "Ruangan",
        (
            _ya_tidak("ruang_tunggu", 1, "Ruang tunggu", 1),
            _ya_tidak("ruang_pendaftaran", 2, "Ruang pendaftaran", 1),
            _ya_tidak("ruang_pemeriksaan", 3, "Ruang pemeriksaan", 2),
            _ya_tidak("ruang_gawat_darurat", 4, "Ruang gawat darurat", 2),
            _ya_tidak("ruang_rawat_jalan", 5, "Ruang rawat jalan", 2),
            _ya_tidak("ruang_rawat_inap", 6, "Ruang rawat inap", 2),
            _ya_tidak("ruang_operasi", 7, "Ruang operasi", 2),
            _ya_tidak("ruang_rawat_intensif", 8, "Ruang rawat intensif", 2),
            _ya_tidak("ruang_radiologi", 9, "Ruang radiologi", 2),
            _ya_tidak("ruang_laboratorium", 10, "Ruang laboratorium", 1),
            _ya_tidak("ruang_apotek_farmasi", 11, "Ruang apotek/farmasi", 1),
            _ya_tidak("ruang_rehabilitasi_medik", 12, "Ruang rehabilitasi medik", 2),
            _ya_tidak("ruang_pengelolaan_limbah", 13, "Ruang pengelolaan limbah", 1),
            _ya_tidak("kamar_jenazah", 14, "Kamar jenazah", 1),
            _ya_tidak(
                "ruang_administrasi_manajemen",
                15,
                "Ruang administrasi dan manajemen",
                1,
                label_pdf="Ruang adminitrasi dan manajemen",
            ),
            _ya_tidak("ruang_rekam_medis", 16, "Ruang rekam medis", 1),
            _ya_tidak("toilet_pasien", 17, "Toilet pasien", 1),
            _ya_tidak("kantin", 18, "Kantin", 1),
            _ya_tidak("ruang_ibadah", 19, "Ruang ibadah", 1),
        ),
    ),
    Kelompok(
        "prasarana_ruang_tunggu",
        "Prasarana di ruang tunggu",
        (
            _ya_tidak("dispenser_air_mineral", 1, "Dispenser/air mineral", 1),
            _ya_tidak("pendingin_ruangan", 2, "Pendingin ruangan", 1),
            _ya_tidak("tempat_sampah_medis", 3, "Tempat sampah medis", 1),
            _ya_tidak("tempat_sampah_non_medis", 4, "Tempat sampah non-medis", 1),
            _ya_tidak("televisi", 5, "Televisi", 1),
            _ya_tidak("koran_majalah", 6, "Koran dan/atau majalah", 1),
            _ya_tidak("sistem_antrian", 7, "Sistem antrian", 2),
            _ya_tidak(
                "sistem_kepuasan_pelayanan", 8, "Sistem kepuasan pelayanan", 1, label_pdf="Sistem kepuasaan pelayanan"
            ),
            _ya_tidak("jaringan_internet_wifi", 9, "Jaringan internet (WIFI)", 1),
        ),
    ),
    Kelompok(
        "prasarana_lainnya",
        "Prasarana lainnya",
        (
            _ya_tidak("ambulans", 1, "Ambulans", 2),
            _ya_tidak("instalasi_gas_medik", 2, "Sistem Instalasi Gas medik", 2),
            _ya_tidak("apar", 3, "Alat Pemadam Api Ringan (APAR)", 2),
        ),
    ),
    Kelompok(
        "layanan_tambahan",
        "Layanan tambahan lainnya",
        (
            _ya_tidak("homecare", 1, "Perawatan di rumah (homecare)", 2),
            _ya_tidak("telemedicine", 2, "Telemedicine", 1),
            _ya_tidak("pendaftaran_antrian_daring", 3, "Sistem pendaftaran antrian daring (online)", 1),
        ),
    ),
)

SEMUA_BUTIR = tuple(b for k in KELOMPOK for b in k.butir)
ITEM = tuple(b.kode for b in SEMUA_BUTIR)
BUTIR = {b.kode: b for b in SEMUA_BUTIR}
KELOMPOK_BUTIR = {b.kode: k for k in KELOMPOK for b in k.butir}

# Maksimum Nilai Aspek (b) dihitung dari katalog (= 57 untuk formulir saat ini; diuji terhadap PDF).
NILAI_MAKS = sum(k.nilai_maks for k in KELOMPOK)
NILAI_MIN = sum(b.nilai_min for b in SEMUA_BUTIR)


def pilihan_field(kode):
    """Daftar (kode, label) pilihan sah satu butir untuk field model (termasuk BELUM_DIJAWAB)."""
    return [(BELUM_DIJAWAB, LABEL_BELUM_DIJAWAB), *((p.kode, p.label) for p in BUTIR[kode].pilihan)]


def nilai_sah(kode):
    """Semua nilai yang boleh tersimpan untuk butir `kode` (dipakai CHECK constraint & validasi)."""
    return [BELUM_DIJAWAB, *BUTIR[kode].kode_pilihan]
