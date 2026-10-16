"""Katalog Aspek SDM: kategori dokter, 17 spesialisasi resmi, dan butir pilihan manual.

Modul Python murni (tanpa Django ORM) agar dapat dipakai model, parser OCR, dan
aturan nilai tanpa saling bergantung. Redaksi label mengikuti bagian
"B. ASPEK SUMBER DAYA MANUSIA" pada formulir resmi; salah ketik yang jelas pada
formulir (mis. "adminsitrasi", "Supprots") ditulis dengan ejaan benar di UI,
sedangkan template PDF resmi tidak diubah.

Peta gelar -> spesialisasi di bawah hanya dipakai parser sebagai SARAN. Keputusan
akhir selalu milik admin (Verifikasi Tahap 1 dan 2).
"""

# ---------------------------------------------------------------------------
# Kategori dokter
# ---------------------------------------------------------------------------

DOKTER_UMUM = "DOKTER_UMUM"
DOKTER_SPESIALIS = "DOKTER_SPESIALIS"
DOKTER_LAINNYA = "DOKTER_LAINNYA"
BELUM_TERKLASIFIKASI = "BELUM_TERKLASIFIKASI"

KATEGORI_DOKTER = (
    (DOKTER_UMUM, "Dokter umum"),
    (DOKTER_SPESIALIS, "Dokter spesialis"),
    (DOKTER_LAINNYA, "Dokter lainnya (mis. dokter gigi)"),
    (BELUM_TERKLASIFIKASI, "Belum terklasifikasi"),
)

# ---------------------------------------------------------------------------
# Spesialisasi: 17 kategori resmi (urutan formulir) + "lainnya"
# ---------------------------------------------------------------------------

SPESIALISASI_RESMI = (
    ("PENYAKIT_DALAM", "Penyakit dalam"),
    ("BEDAH", "Bedah"),
    ("MATA", "Mata"),
    ("THT_KL", "Telinga hidung tenggorokan-bedah kepala leher (THT-KL)"),
    ("SARAF", "Saraf"),
    ("JANTUNG_PEMBULUH_DARAH", "Jantung dan pembuluh darah"),
    ("KEDOKTERAN_JIWA", "Kedokteran jiwa"),
    ("PARU", "Paru"),
    ("ORTHOPEDI_TRAUMATOLOGI", "Orthopedi dan traumatology"),
    ("UROLOGI", "Urologi"),
    ("BEDAH_SARAF", "Bedah saraf"),
    ("BEDAH_THORAX_KARDIAK_VASKULER", "Bedah thorax kardiak dan vaskuler"),
    ("BEDAH_MULUT", "Bedah mulut"),
    ("ANASTESI", "Anastesi"),
    ("KEDOKTERAN_FISIK_REHABILITASI", "Kedokteran fisik dan rehabilitasi"),
    ("RADIOLOGI", "Radiologi"),
    ("GIZI_KLINIK", "Gizi klinik"),
)
KODE_SPESIALISASI_RESMI = tuple(kode for kode, _ in SPESIALISASI_RESMI)
LABEL_SPESIALISASI_RESMI = dict(SPESIALISASI_RESMI)

# Alur input sederhana (jumlah dokter): satu kolom bilangan bulat per kategori resmi pada AspekSDM.
# Nama field = "jumlah_" + kode spesialisasi huruf kecil; dokter umum memiliki field tersendiri.
FIELD_JUMLAH_DOKTER_UMUM = "jumlah_dokter_umum"
FIELD_JUMLAH_SPESIALIS = {kode: f"jumlah_{kode.lower()}" for kode, _ in SPESIALISASI_RESMI}
FIELD_JUMLAH = (FIELD_JUMLAH_DOKTER_UMUM, *FIELD_JUMLAH_SPESIALIS.values())

# Spesialisasi di luar 17 kategori resmi: tetap boleh ada di daftar final dan ikut
# total dokter, tetapi TIDAK memengaruhi nilai kategori resmi.
SPESIALISASI_LAINNYA = "LAINNYA"
SPESIALISASI = (*SPESIALISASI_RESMI, (SPESIALISASI_LAINNYA, "Spesialisasi lain (di luar 17 kategori resmi)"))

# Gelar "Sp.<kode>" -> spesialisasi resmi. Kunci = segmen pertama kode gelar dalam
# huruf besar (mis. "Sp.PD-KGEH" -> "PD", "Sp.B(K)Onk" -> "B", "Sp.An-TI" -> "AN").
GELAR_SPESIALISASI_RESMI = {
    "PD": "PENYAKIT_DALAM",
    "B": "BEDAH",
    "M": "MATA",
    "THT": "THT_KL",  # Sp.THT (gelar lama) / Sp.THT-KL / Sp.THT-BKL
    "N": "SARAF",
    "S": "SARAF",  # gelar lama spesialis saraf; tetap hanya saran
    "JP": "JANTUNG_PEMBULUH_DARAH",
    "KJ": "KEDOKTERAN_JIWA",
    "P": "PARU",
    "OT": "ORTHOPEDI_TRAUMATOLOGI",
    "U": "UROLOGI",
    "BS": "BEDAH_SARAF",
    "BTKV": "BEDAH_THORAX_KARDIAK_VASKULER",
    "BM": "BEDAH_MULUT",
    "BMM": "BEDAH_MULUT",
    "AN": "ANASTESI",
    "KFR": "KEDOKTERAN_FISIK_REHABILITASI",
    "RAD": "RADIOLOGI",
    "GK": "GIZI_KLINIK",
}

# Gelar spesialis yang dikenal tetapi BUKAN bagian 17 kategori resmi (saran "lainnya").
# Gelar yang tidak ada di kedua peta -> parser memberi BELUM_TERKLASIFIKASI (tidak menebak).
GELAR_SPESIALISASI_LAIN = {
    "A": "Anak",
    "OG": "Obstetri dan ginekologi",
    "KK": "Kulit dan kelamin",
    "DV": "Dermatologi dan venereologi",
    "DVE": "Dermatologi, venereologi, dan estetika",
    "PK": "Patologi klinik",
    "PA": "Patologi anatomik",
    "MK": "Mikrobiologi klinik",
    "F": "Kedokteran forensik",
    "FM": "Kedokteran forensik dan medikolegal",
    "KN": "Kedokteran nuklir",
    "ONK": "Onkologi radiasi",
    "BA": "Bedah anak",
    "BP": "Bedah plastik",
    "EM": "Kedokteran emergensi",
    "OK": "Kedokteran okupasi",
    "KO": "Kedokteran olahraga",
    "AND": "Andrologi",
    "AK": "Akupunktur medik",
    "FK": "Farmakologi klinik",
}

# Kata kunci kolom keterangan (bila gelar Sp. tidak ada). Dicocokkan sebagai kata utuh,
# frasa terpanjang lebih dulu ("bedah saraf" sebelum "bedah" dan "saraf").
KATA_KUNCI_SPESIALISASI = (
    ("bedah thorax kardiak", "BEDAH_THORAX_KARDIAK_VASKULER"),
    ("bedah toraks kardiak", "BEDAH_THORAX_KARDIAK_VASKULER"),
    ("bedah thorax", "BEDAH_THORAX_KARDIAK_VASKULER"),
    ("bedah toraks", "BEDAH_THORAX_KARDIAK_VASKULER"),
    ("btkv", "BEDAH_THORAX_KARDIAK_VASKULER"),
    ("bedah saraf", "BEDAH_SARAF"),
    ("bedah mulut", "BEDAH_MULUT"),
    ("penyakit dalam", "PENYAKIT_DALAM"),
    ("jantung dan pembuluh darah", "JANTUNG_PEMBULUH_DARAH"),
    ("kedokteran fisik dan rehabilitasi", "KEDOKTERAN_FISIK_REHABILITASI"),
    ("rehabilitasi medik", "KEDOKTERAN_FISIK_REHABILITASI"),
    ("kedokteran jiwa", "KEDOKTERAN_JIWA"),
    ("orthopedi", "ORTHOPEDI_TRAUMATOLOGI"),
    ("ortopedi", "ORTHOPEDI_TRAUMATOLOGI"),
    ("gizi klinik", "GIZI_KLINIK"),
    ("anestesiologi", "ANASTESI"),
    ("anestesi", "ANASTESI"),
    ("anastesi", "ANASTESI"),
    ("radiologi", "RADIOLOGI"),
    ("urologi", "UROLOGI"),
    ("neurologi", "SARAF"),
    ("psikiatri", "KEDOKTERAN_JIWA"),
    ("jantung", "JANTUNG_PEMBULUH_DARAH"),
    ("bedah", "BEDAH"),
    ("saraf", "SARAF"),
    ("mata", "MATA"),
    ("tht", "THT_KL"),
    ("paru", "PARU"),
)
KATA_KUNCI_DOKTER_UMUM = ("dokter umum", "umum")

# ---------------------------------------------------------------------------
# Pilihan manual (bukan dari daftar dokter)
# ---------------------------------------------------------------------------

# (nama field, label UI). Nomor butir tenaga kesehatan dimulai dari 3 karena
# butir 1 (jumlah dokter umum) dan 2 (dokter spesialis) dihitung dari daftar dokter final.
TENAGA_KESEHATAN_MANUAL = (
    ("apoteker", "Apoteker"),
    ("perawat", "Perawat"),
    ("perawat_rehabilitasi_medik", "Perawat rehabilitasi medik"),
    ("fisioterapis", "Fisioterapis"),
    ("terapis_okupasi", "Terapis okupasi"),
    ("dokter_ruang_gawat_darurat", "Dokter di Ruang gawat darurat"),
)
TENAGA_LAINNYA = (
    ("tenaga_administrasi", "Tenaga administrasi"),
    ("tenaga_keamanan", "Tenaga keamanan"),
    ("tenaga_kebersihan", "Tenaga kebersihan"),
)
SERTIFIKASI = (
    ("sertifikasi_hiperkes", "Hiperkes"),
    ("sertifikasi_ak3", "Ahli Keselamatan dan Kesehatan Kerja (AK3)"),
    ("sertifikasi_acls", "Advanced Cardiac Life Supports (ACLS)"),
    ("sertifikasi_atls", "Advanced Trauma Life Supports (ATLS)"),
    ("sertifikasi_btls", "Basic Life Support (BTLS)"),
)
NOMOR_AWAL_TENAGA_KESEHATAN_MANUAL = 3
ITEM_MANUAL = tuple(nama for nama, _ in (*TENAGA_KESEHATAN_MANUAL, *TENAGA_LAINNYA, *SERTIFIKASI))
