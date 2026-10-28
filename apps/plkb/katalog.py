"""Transkripsi PLKB!A1:E148; label dan bobot mandiri, tidak mengambil katalog RS/Pratama.

Nomor sel menjadi kode jawaban stabil. Workbook asli tidak diperlukan pada runtime.
Audit silang seluruh butir/pilihan tersedia pada tests/test_scoring.py.
"""
import hashlib
import json

WORKBOOK_SHA256 = "9d20f952aa942357f08f5aaf16635a13c841455537e49586e1d278751462b0d9"
KEPEMILIKAN = ("Pemerintah pusat", "Pemerintah daerah", "Swasta")
IDENTITAS = [
    {"kode": "alamat", "label": "Alamat", "tipe": "text", "cell": "B6"},
    {"kode": "kode_pos", "label": "Kode Pos", "tipe": "postal", "cell": "B8"},
    {"kode": "nomor_telepon", "label": "Nomor Telepon", "tipe": "phone", "cell": "B9"},
    {"kode": "email", "label": "Alamat e-mail", "tipe": "email", "cell": "B10"},
    {"kode": "npwp", "label": "NPWP", "tipe": "number", "cell": "B11"},
    {"kode": "status_kepemilikan", "label": "Status Kepemilikan", "tipe": "kepemilikan", "cell": "B12"},
    {"kode": "nama_pemilik", "label": "Nama Pemilik/Pimpinan", "tipe": "char", "cell": "B17"},
    {"kode": "telepon_pemilik", "label": "Nomor Telepon/Handphone", "tipe": "phone", "cell": "B18"},
    {"kode": "email_pemilik", "label": "Alamat e-mail", "tipe": "email", "cell": "B19"},
]
PENGESAHAN = [
    {"kode": "kota_penilaian", "label": "Nama Kab/Kota", "tipe": "char", "cell": "B141"},
    {"kode": "tanggal_penilaian", "label": "Tanggal", "tipe": "date", "cell": "B141"},
    {"kode": "tim_penilai", "label": "Nama Tim Penilai", "tipe": "text", "cell": "B147"},
    {"kode": "jabatan_tim", "label": "Jabatan Tim Penilai", "tipe": "char", "cell": "B148"},
    {"kode": "kepala_kantor", "label": "Nama Kepala Kantor Cabang", "tipe": "char", "cell": "D147"},
]


def _skor(row, label, choices, group=""):
    return dict(kode=f"B{row}", cell=f"B{row}", label=label, label_source=label, kelompok=group,
                pilihan=[dict(kode=f"C{row + n}", label=text, skor=score) for n, (text, score) in enumerate(choices)])


def _ya(row, label, group=""):
    return _skor(row, label, (("Tidak", 0), ("Ya", 2)), group)


LEGALITAS = [
    dict(kode=f"A{row}", cell=f"B{row}", label=(f"Paling sedikit memiliki ruang — {label}" if row in (25, 26, 27) else label),
         label_source=label, kelompok="Paling sedikit memiliki ruang" if row in (25, 26, 27) else "",
         pilihan=[dict(kode="ya", label="Ya"), dict(kode="tidak", label="Tidak")])
    for row, label in (
        (22, "Surat Izin Operasional"), (23, "Nomor Pokok Wajib Pajak (NPWP)"),
        (25, "a. ruang kantor/adminitrasi"), (26, "b. ruang teori"), (27, "c. ruang praktik"),
        (28, "Memiliki program pelatihan kerja berbasis kompetensi kerja bagi penyandang disabilitas"),
        (29, "Memiliki sistem evaluasi pembelajaran"),
        (30, "Memberikan sertifikat pelatihan dan/atau sertifikat kompetensi kerja"),
        (31, "Pekerja terdaftar sebagai Peserta BPJS Ketenagakerjaan"),
    )
]
ASPEK = [
    dict(kode="sdm", label="B. ASPEK SUMBER DAYA MANUSIA", bobot=4, cell_bobot="D129", cell_nilai="E44", items=[
        _skor(35, "Jumlah instruktur", (("1 - 3", 2), ("3 - 6", 4), ("> 6", 6))),
        _ya(38, "Tenaga adminsitrasi"), _ya(40, "Tenaga keamanan"), _ya(42, "Tenaga kebersihan"),
    ]),
    dict(kode="sarpras", label="C. ASPEK SARANA DAN PRASARANA", bobot=3, cell_bobot="D130", cell_nilai="E102", items=[
        _skor(49, "Kepemilikan", (("Sewa", 0), ("Milik", 2)), "Bangunan"),
        _ya(51, "Berada di jalan utama", "Bangunan"),
        _skor(53, "Akses jalan", (("Satu arah", 0), ("Dua arah", 2)), "Bangunan"),
        _ya(55, "Dilewati kendaran umum", "Bangunan"),
        _skor(57, "Tempat parkir", (("Tidak ada", 0), ("Ada untuk kendaraan roda dua", 1),
              ("Ada untuk kendaraan roda empat", 1), ("Ada untuk kendaraan roda dua dan empat", 2)), "Bangunan"),
        _ya(61, "Sarana air bersih", "Bangunan"), _ya(63, "Genset", "Bangunan"),
        _ya(66, "Ruang tunggu", "Ruangan"), _ya(68, "Ruang kelas", "Ruangan"),
        _ya(70, "Ruang adminitrasi dan manajemen", "Ruangan"),
        _ya(72, "Ruang bengkel/workshop/praktek", "Ruangan"),
        _ya(74, "Toilet", "Ruangan"), _ya(76, "Kantin", "Ruangan"),
        *[_ya(row, label, "Prasarana Penunjang (di ruangan yang dapat diakses oleh peserta)") for row, label in (
            (79, "Dispenser/tempat minum"), (81, "Pendingin ruangan"), (83, "Tempat sampah"), (85, "Televisi"),
            (87, "Koran dan/atau majalah"), (89, "Sistem kepuasaan pelayanan"),
            (91, "Jaringan internet (Wi-Fi)"), (93, "Alat Pemadam Api Ringan (APAR)"),
        )],
        _ya(96, "Pelatihan daring", "Layanan tambahan lainnya"),
        _ya(98, "Memberikan sertifikat pelatihan", "Layanan tambahan lainnya"),
        _ya(100, "Informasi pasar kerja", "Layanan tambahan lainnya"),
    ]),
    dict(kode="lainnya", label="D. ASPEK LAINNYA", bobot=2, cell_bobot="D131", cell_nilai="E125", items=[
        _ya(107, "Standar pelayanan", "Legal"), _ya(109, "Prosedur administrasi dan pelaporan", "Legal"),
        _ya(111, "Kesediaan memasang logo LPKK dan media informasi", "Legal"),
        _skor(113, "Jumlah hari operasional", (("< 5 hari seminggu", 1), ("5 - 7 hari seminggu", 2)), "Legal"),
        _skor(115, "Jam operasional", (("< 8 jam per hari", 1), ("8 - 24 jam per hari", 2)), "Legal"),
        _skor(117, "Jumlah program pelatihan kerja berbasis kompetensi kerja bagi penyandang disabilitas",
              (("1 - 4", 1), ("> 4", 4)), "Legal"),
        _skor(119, "Memiliki sistem evaluasi pembelajaran", (("Tidak", 0), ("Ada", 3)), "Legal"),
        _skor(121, "Terdaftar pada Sistem Informasi Ketenagakerjaan", (("Tidak", 0), ("Ada", 4)), "Legal"),
        _skor(123, "Terakreditasi dari lembaga akreditasi", (("Tidak", 0), ("Ada", 4)), "Legal"),
    ]),
]
for _aspect in ASPEK:
    _aspect["maksimum"] = sum(max(p["skor"] for p in i["pilihan"]) for i in _aspect["items"])
ITEM_SKOR = tuple(i for a in ASPEK for i in a["items"])
MAKSIMUM = 242  # PLKB!A134, verified against every indicator maximum and D129:D131.
SUMBER = dict(sumber="formulir-kredensialing-plkb.xlsx", sheet="PLKB", workbook_sha256=WORKBOOK_SHA256,
              identitas=IDENTITAS, pengesahan=PENGESAHAN, legalitas=LEGALITAS, aspek=ASPEK,
              maksimum=MAKSIMUM, kategori=[("> 75%", "A"), ("50% - 75%", "B"), ("< 50%", "C")])
VERSI = hashlib.sha256(json.dumps(SUMBER, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
if sum(a["maksimum"] * a["bobot"] for a in ASPEK) != MAKSIMUM:
    raise RuntimeError("Katalog PLKB tidak sesuai penyebut PLKB!A134.")
