"""
Settings project Kredensial PLKK.

Default ditujukan untuk development di localhost (SQLite, DEBUG aktif).
Semua nilai yang berbeda antar-lingkungan dibaca dari environment variable
(opsional lewat file .env, lihat .env.example) sehingga perpindahan ke
PostgreSQL / server tidak memerlukan perubahan kode.
"""

import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from config.deploy import buat_databases, host_vercel

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Keamanan dasar
# ---------------------------------------------------------------------------

# Vercel menyetel VERCEL=1 (dan VERCEL_ENV=production|preview|development) pada runtime maupun build.
EM_VERCEL = bool(os.environ.get("VERCEL"))
MONITORING_EKSPOR_AKTIF = env_bool("MONITORING_EKSPOR_AKTIF", default=False)
# Mode pemeliharaan (persiapan migrasi layanan). True: semua halaman/endpoint aplikasi ditutup (503) untuk siapa pun,
# KECUALI akun di PLKK_MAINTENANCE_AKUN yang aktif dan memegang izin monitoring eksplisit -> Monitoring Nasional dan
# aplikasi Kredensialing PLKK (rute eksplisit saja; lihat apps/core/pemeliharaan.py).
# Daftar akun sengaja konstanta (bukan env): tidak dapat diperluas lewat konfigurasi. Lihat apps/core/pemeliharaan.py.
VERCEL_ENV = os.environ.get("VERCEL_ENV", "").strip().lower() if EM_VERCEL else ""
# Preview Vercel berbagi Neon + Blob PRODUCTION (temuan audit 2026-11-25, kontrol #31). Selama data Preview belum terisolasi,
# deployment Preview SELALU dalam mode pemeliharaan (hanya akun allowlist), kecuali PLKK_PREVIEW_DATA_TERISOLASI=True disetel
# setelah env DATABASE_URL/BLOB_READ_WRITE_TOKEN Preview benar-benar menunjuk ke data uji terpisah.
PLKK_PREVIEW_DATA_TERISOLASI = env_bool("PLKK_PREVIEW_DATA_TERISOLASI", default=False)
PLKK_MAINTENANCE_MODE = env_bool("PLKK_MAINTENANCE_MODE", default=False) or (
    VERCEL_ENV == "preview" and not PLKK_PREVIEW_DATA_TERISOLASI
)
PLKK_MAINTENANCE_AKUN = ("plkkmonitor",)

# Lokal: DEBUG aktif secara default. Di Vercel, hanya Development yang boleh opt-in;
# Production, Preview dan lingkungan yang tak dikenal selalu memakai halaman galat generik.
DEBUG = (not EM_VERCEL or VERCEL_ENV == "development") and env_bool("DJANGO_DEBUG", default=not EM_VERCEL)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG or EM_VERCEL:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY wajib diisi jika DJANGO_DEBUG=False atau berjalan di Vercel.")
    # Hanya untuk development lokal (tidak pernah dipakai bila DEBUG=False maupun di Vercel).
    SECRET_KEY = "django-insecure-dev-only-ganti-di-env"

# Host dan origin tepercaya HANYA dari environment (tidak ada hostname yang di-hardcode). Di Vercel, hostname
# deployment dari system environment variables (VERCEL_URL dst.) ditambahkan otomatis; domain kustom lewat env.
_HOST_VERCEL = host_vercel(os.environ)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1") + [h for h in _HOST_VERCEL if h not in env_list("DJANGO_ALLOWED_HOSTS")]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS") + [f"https://{h}" for h in _HOST_VERCEL]

# Di balik proxy Vercel koneksi ke Django berupa HTTP; skema asli dari X-Forwarded-Proto. Tanpa ini Django menganggap
# request tidak aman dan pemeriksaan origin CSRF gagal. Hanya dipercaya bila memang di balik proxy (default: di Vercel).
if env_bool("DJANGO_BEHIND_PROXY", default=EM_VERCEL):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Cookie hanya lewat HTTPS saat DEBUG mati (produksi). Dapat dimatikan eksplisit untuk uji lokal via HTTP.
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", default=not DEBUG)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", default=not DEBUG)
SESSION_COOKIE_HTTPONLY = True
# Produksi (DEBUG mati): cookie sesi berawalan `__Host-` -> wajib Secure, Path=/, tanpa Domain, sehingga subdomain lain dari domain
# induk tidak dapat menanam/menimpa cookie sesi (cookie tossing). Lokal/test (DEBUG) tetap `sessionid`. Mengganti nama = semua sesi
# lama berakhir sekali saat rilis (pengguna masuk ulang).
SESSION_COOKIE_NAME = os.environ.get("SESSION_COOKIE_NAME", "sessionid" if DEBUG else "__Host-plkk_sesi")
# Opsional: SECURE_SSL_REDIRECT (Vercel sudah mengalihkan HTTP ke HTTPS). HSTS: di Vercel dikirim edge (max-age 2 tahun) sehingga
# Django tidak menambah header kedua; di luar Vercel (VPS) default 1 tahun bila DEBUG mati.
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", default=False)
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0" if (EM_VERCEL or DEBUG) else "31536000"))
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Alamat klien untuk pembatas percobaan (login, PIN): kosong (Vercel) = header `x-real-ip` yang ditimpa edge Vercel; berisi nama
# header (VPS: X-Real-IP dari Nginx) = hanya dibaca bila sambungan datang dari proxy lokal; `REMOTE_ADDR` = header tidak pernah
# dibaca. Lihat apps.kredensial.pin.alamat_klien. Server non-Vercel dengan DEBUG mati WAJIB mengisinya (system check core.W002).
IP_KLIEN_HEADER = os.environ.get("DJANGO_IP_KLIEN_HEADER", "").strip()


# ---------------------------------------------------------------------------
# Aplikasi
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Aplikasi project
    "apps.core",
    "apps.accounts",
    "apps.faskes",
    "apps.kredensial",
    "apps.pratama",
    "apps.plkb",
    "apps.documents",
    "apps.ocr",
    "apps.scoring",
    "apps.sdm",
    "apps.sarpras",
    "apps.aspek_lainnya",
    "apps.export_pdf",
    "apps.monitoring",
]

MIDDLEWARE = [
    "apps.core.keamanan.HeaderKeamananMiddleware",  # paling luar: CSP/XFO/Permissions-Policy juga pada respons 503 pemeliharaan
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.pemeliharaan.PemeliharaanMiddleware",  # saklar PLKK_MAINTENANCE_MODE: tutup aplikasi kecuali akun allowlist
    "apps.core.keamanan.BatasIdUrlMiddleware",  # ID URL di luar rentang BIGINT -> 404 (bukan 500)
    "apps.accounts.middleware.LoginDiperlukanMiddleware",
    "apps.accounts.cakupan.CakupanCabangMiddleware",  # RBAC Kanwil/Kantor Cabang (saklar RBAC_CABANG_AKTIF, hanya dengan AUTH_WAJIB)
    "apps.kredensial.pemilik.PemilikBrowserMiddleware",  # mode demo: kredensial hanya untuk browser pembuatnya (saklar)
    "apps.monitoring.draft.DraftDihapusMiddleware",  # draft yang dihapus tim monitoring (soft delete) tidak dapat dibuka/diubah
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.konkurensi.KonflikKonkurensiMiddleware",  # deadlock/serialization failure -> 409, bukan 500
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.pratama.context.demo_lokal",
                "apps.faskes.context.pengelolaan_klasifikasi",
                "apps.plkb.context.navigasi",
                "apps.core.context.pemeliharaan_admin",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# ---------------------------------------------------------------------------
# Database
# Default SQLite untuk localhost. Untuk PostgreSQL set DB_ENGINE=postgresql
# beserta DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT (perlu paket psycopg).
# ---------------------------------------------------------------------------

DB_ENGINE = os.environ.get("DB_ENGINE", "sqlite").strip().lower()

# DATABASE_URL (mis. dari Neon) -> PostgreSQL via psycopg. Tanpa DATABASE_URL: perilaku lokal existing
# (SQLite default, atau PostgreSQL lewat DB_ENGINE/DB_*). Lihat config/deploy.py.
DATABASES = buat_databases(os.environ, BASE_DIR)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# Autentikasi
# ---------------------------------------------------------------------------

# Login Google (OpenID Connect) khusus domain email BPJS Ketenagakerjaan, dikendalikan saklar AUTH_WAJIB:
#   AUTH_WAJIB=False (default) : mode demo tanpa login (semua halaman terbuka; aktor audit = user internal `system-demo`).
#   AUTH_WAJIB=True            : semua halaman (termasuk unduhan dokumen/PDF) hanya untuk pengguna yang sudah masuk.
# Pembatasan domain dicek di server (apps/accounts/oauth.py). django.contrib.auth + custom User terpasang; route /admin/ TIDAK dipasang.
AUTH_USER_MODEL = "accounts.User"
AUTH_WAJIB = env_bool("AUTH_WAJIB", default=False)
AUTH_DOMAIN_DIIZINKAN = os.environ.get("AUTH_DOMAIN_DIIZINKAN", "bpjsketenagakerjaan.go.id").strip().lower()
GOOGLE_OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
GOOGLE_OAUTH_CLIENT_SECRET = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
# Opsional: redirect URI tetap (harus persis sama dengan yang didaftarkan di Google Cloud). Kosong = dibangun dari request.
GOOGLE_OAUTH_REDIRECT_URI = os.environ.get("GOOGLE_OAUTH_REDIRECT_URI", "").strip()
LOGIN_URL = "accounts:masuk"
TEST_RUNNER = "config.testrunner.RunnerTestMandiri"  # test tidak bergantung pada AUTH_WAJIB/kredensial Google di .env
# Login tidak disimpan: cookie sesi hilang saat browser ditutup (membuka web lagi = login ulang), dan sesi yang dibiarkan
# terbuka berakhir otomatis setelah SESSION_MAKS_JAM jam. Hanya berlaku bila AUTH_WAJIB aktif (mode demo tidak memakai sesi).
SESSION_EXPIRE_AT_BROWSER_CLOSE = env_bool("SESSION_EXPIRE_AT_BROWSER_CLOSE", default=AUTH_WAJIB)
SESSION_COOKIE_AGE = int(os.environ.get("SESSION_MAKS_JAM", "8")) * 3600
if AUTH_WAJIB and not (GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET and AUTH_DOMAIN_DIIZINKAN):
    raise ImproperlyConfigured("AUTH_WAJIB=True memerlukan GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET, dan AUTH_DOMAIN_DIIZINKAN.")

# GERBANG "PRODUCTION WAJIB LOGIN" (temuan audit CRITICAL 2026-11-25, kontrol #5/#22): aplikasi utama dulu terbuka untuk siapa pun
# tanpa login. Di Vercel Production, bila AUTH_WAJIB mati aplikasi diperlakukan seperti mode pemeliharaan (hanya akun allowlist),
# sehingga mematikan PLKK_MAINTENANCE_MODE TIDAK otomatis membuka aplikasi tanpa login. Membuka mode publik tanpa login harus
# keputusan eksplisit pemilik: PLKK_IZINKAN_TANPA_LOGIN=True (tidak disarankan). Lokal/test tidak terpengaruh.
PLKK_IZINKAN_TANPA_LOGIN = env_bool("PLKK_IZINKAN_TANPA_LOGIN", default=not (EM_VERCEL and VERCEL_ENV == "production"))
PLKK_TERTUTUP_TANPA_LOGIN = not AUTH_WAJIB and not PLKK_IZINKAN_TANPA_LOGIN

# RBAC Kanwil / Kantor Cabang (apps.accounts.cakupan). DEFAULT MATI; efektif hanya bila AUTH_WAJIB=True. Hidup: setiap pengguna
# login WAJIB punya PenugasanAkses aktif (KC / KANWIL / PUSAT); tanpa penugasan = 403 di semua halaman aplikasi. Pengajuan hanya
# terlihat dalam cakupan penugasan (KC: kantornya; KANWIL: seluruh KC di Kanwilnya; PUSAT: nasional, hanya-baca). Menulis hanya
# untuk peran KC pada kantornya sendiri (keputusan bisnis terbuka: lihat docs/SECURITY-HARDENING.md). Butuh migrasi accounts.0002.
RBAC_CABANG_AKTIF = env_bool("RBAC_CABANG_AKTIF", default=False)

# Pembatasan sumber daya (kontrol #12): total byte file tersimpan per pengajuan (dokumen + PDF export + PDF bertanda tangan,
# termasuk versi lama) dan jumlah pengajuan baru per pembuat per 24 jam. Melebihi -> ditolak dengan pesan, tidak ada yang ditulis.
KREDENSIAL_KUOTA_PENYIMPANAN_MB = int(os.environ.get("KREDENSIAL_KUOTA_PENYIMPANAN_MB", "150"))
KREDENSIAL_MAKS_PENGAJUAN_PER_HARI = int(os.environ.get("KREDENSIAL_MAKS_PENGAJUAN_PER_HARI", "50"))

# Pembatas login per AKUN (selain per klien): menahan tebak sandi terdistribusi dari banyak alamat IP terhadap satu akun.
LOGIN_MAKS_GAGAL_PER_AKUN = int(os.environ.get("LOGIN_MAKS_GAGAL_PER_AKUN", "10"))

# Dashboard monitoring nasional (apps.monitoring): URL tersembunyi + login dan izin tersendiri (BUKAN cookie plkk_pemilik, BUKAN
# login Google; tidak mengubah AUTH_WAJIB). URL tersembunyi hanya mengurangi sorotan, BUKAN pengaman: yang melindungi data adalah
# login + izin `monitoring.akses_monitoring` yang diberikan eksplisit. Akun dibuat dengan `manage.py siapkan_akun_monitoring`.
MONITORING_URL_PREFIKS = os.environ.get("MONITORING_URL_PREFIKS", "bpjstkoklokem").strip().strip("/")
if not re.fullmatch(r"[A-Za-z0-9_-]{3,60}", MONITORING_URL_PREFIKS):
    raise ImproperlyConfigured("MONITORING_URL_PREFIKS hanya boleh huruf, angka, '-' atau '_' (3-60 karakter, satu segmen).")
MONITORING_IDLE_MENIT = int(os.environ.get("MONITORING_IDLE_MENIT", "30"))  # sesi berakhir setelah sekian menit tanpa aktivitas
MONITORING_SESI_MAKS_JAM = int(os.environ.get("MONITORING_SESI_MAKS_JAM", "8"))  # batas mutlak sejak masuk
SESSION_COOKIE_SAMESITE = "Lax"  # Lax (bukan Strict): alur login Google (AUTH_WAJIB=True) kembali dari domain lain

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# ---------------------------------------------------------------------------
# Internasionalisasi
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "id"
TIME_ZONE = "Asia/Jakarta"
USE_I18N = True
USE_TZ = True


# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"


# ---------------------------------------------------------------------------
# Cakupan Kredensial PLKK Rumah Sakit
#
# Faskes yang ditandai NON_RUMAH_SAKIT tidak pernah dapat dipakai. Selama
# klasifikasi masih diverifikasi bertahap, faskes BELUM_DIVERIFIKASI tetap
# boleh dipilih; set False untuk mode ketat (hanya RUMAH_SAKIT).
# ---------------------------------------------------------------------------

KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI = env_bool("KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI", default=True)

# Klasifikasi jenis faskes (fondasi multi-form RS / PLKK Pratama). DEFAULT MATI: hanya aktif bila
# KLASIFIKASI_FASKES_AKTIF diisi 1/true/yes/on secara eksplisit.
#   - Mati  -> alur "Buat Kredensial Baru" seperti sebelumnya (berdasarkan cakupan rumah sakit), KECUALI faskes yang
#              sudah ditetapkan berjenis non-RS (Klinik, Puskesmas, dst.): itu tidak pernah memakai formulir RS,
#              walau scope_rumah_sakit-nya diubah. Halaman klasifikasi menjawab 404.
#   - Hidup -> jenis faskes ditampilkan, dan kredensial hanya dapat dibuat bila jenis faskes sudah diverifikasi
#              DAN formulirnya tersedia (Rumah sakit; Pratama butuh FORMULIR_PRATAMA_AKTIF). Faskes belum
#              diverifikasi tidak pernah dianggap rumah sakit.
# Saklar ini HANYA routing. Ia tidak membuka halaman pengelolaan klasifikasi (lihat saklar berikut).
# Lihat apps.faskes.klasifikasi.
KLASIFIKASI_FASKES_AKTIF = env_bool("KLASIFIKASI_FASKES_AKTIF", default=False)

# Pengelolaan klasifikasi (halaman /faskes/klasifikasi/ + /faskes/<id>/klasifikasi/), terpisah dari routing di atas agar
# petugas dapat mengklasifikasikan bertahap selama routing lama tetap berjalan. DEFAULT MATI. Efektif hanya bila
# AUTH_WAJIB=True; mengubah klasifikasi tetap butuh pengguna login aktif + izin EKSPLISIT `faskes.klasifikasi_jenis_faskes`
# (langsung atau lewat grup; superuser tidak otomatis lolos). Pemberian izin: manage.py kelola_izin_klasifikasi.
# Hidup + AUTH_WAJIB=False -> tetap ditolak (404) dan system check faskes.W001 memperingatkan.
KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF = env_bool("KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF", default=False)

# PR25: pengisian Pratama memerlukan KEDUA saklar. Tidak mengaktifkan perubahan klasifikasi/login.
FORMULIR_PRATAMA_AKTIF = env_bool("FORMULIR_PRATAMA_AKTIF", default=False)

# Routing bawaan dari NAMA faskes untuk jenis yang BELUM diverifikasi (RS/RSUD/Rumah Sakit -> RS; Klinik, Puskesmas/Pusat
# Kesehatan Masyarakat -> Pratama; tanpa penanda -> RS sebagai default routing; penanda bertentangan -> ditolak untuk ditinjau).
# DEFAULT MATI dan hanya berlaku bila KLASIFIKASI_FASKES_AKTIF juga hidup. BUKAN klasifikasi resmi: Faskes.jenis_faskes tidak
# pernah diubah; klasifikasi terverifikasi selalu didahulukan; dasar keputusan dicatat di Kredensial.dasar_formulir.
ROUTING_NAMA_FASKES_AKTIF = env_bool("ROUTING_NAMA_FASKES_AKTIF", default=False)

# Faskes baru / tidak ada di daftar master: tombol "+ Faskes Baru / Tidak Ada di Daftar" pada "Buat Kredensial Baru". Pengguna
# mengetik nama faskes, memilih jenis faskes, dan memilih formulir (RS; Pratama hanya bila Formulir Pratama aktif); kode tidak
# diminta. Entri disimpan sebagai Faskes bersumber FASKES_BARU berkode sementara "BARU-...": bukan master resmi, tidak pernah
# tampil di dropdown master, tidak dapat diklasifikasikan. Routing otomatis faskes master tidak berubah. DEFAULT MATI. Tanpa login
# (AUTH_WAJIB=False) siapa pun yang membuka situs dapat membuat entri ini. Lihat apps.faskes.faskes_baru.
FASKES_BARU_AKTIF = env_bool("FASKES_BARU_AKTIF", default=False)

# Kredensial per browser (mode demo tanpa login, AUTH_WAJIB=False): dashboard hanya memuat kredensial yang dibuat browser
# ini, dan semua halaman kredensial/<pk>/... (detail, formulir, hasil, dokumen, PDF) 404 untuk browser lain. Identitas =
# cookie acak `plkk_pemilik`; server menyimpan hash-nya saja. BUKAN login: cookie hilang = akses dari browser itu hilang.
# Kredensial lama tanpa pemilik tidak dapat dibuka siapa pun selama saklar hidup (data tetap). DEFAULT MATI. Dengan
# AUTH_WAJIB=True saklar ini tidak berlaku. Lihat apps.kredensial.pemilik.
KREDENSIAL_PER_BROWSER_AKTIF = env_bool("KREDENSIAL_PER_BROWSER_AKTIF", default=False)

# PLKB mandiri (tanpa master faskes). Default OFF: pembuatan/pengisian ditutup; hasil historis tetap mengikuti
# kebijakan kepemilikan existing. Memerlukan migration plkb.0001 sebelum diaktifkan.
PLKB_AKTIF = env_bool("PLKB_AKTIF", default=False)

# Hapus permanen kredensial (Draft / Sedang diisi tanpa PDF resmi). Tidak dapat dibatalkan dan ikut menghapus file di storage,
# jadi DEFAULT MATI: hanya aktif bila HAPUS_KREDENSIAL_AKTIF diisi 1/true/yes/on secara eksplisit, DAN:
#   - AUTH_WAJIB=True  -> hanya pengguna login dengan izin `kredensial.delete_kredensial` (default: tidak ada);
#   - AUTH_WAJIB=False -> setiap penghapusan wajib PIN 10 digit = HAPUS_DRAFT_SECRET (+ rate limit di database).
#     Tanpa HAPUS_DRAFT_SECRET yang valid, fitur tetap mati.
# Saat mati, halaman konfirmasi dan POST hapus menjawab 404 (diperiksa di server) dan tombol di dashboard tidak tampil.
# Lihat apps.kredensial.services.hapus_aktif / boleh_menghapus dan apps.kredensial.pin.
HAPUS_KREDENSIAL_AKTIF = env_bool("HAPUS_KREDENSIAL_AKTIF", default=False)
# PIN hapus draft (tepat 10 digit angka) milik pemilik aplikasi. RAHASIA: hanya dari environment (Vercel: Sensitive),
# tanpa nilai default; jangan pernah ditulis ke kode, template, log, atau file yang di-commit.
HAPUS_DRAFT_SECRET = os.environ.get("HAPUS_DRAFT_SECRET", "").strip()


# ---------------------------------------------------------------------------
# Penyimpanan dokumen (upload, PDF hasil generate, PDF bertanda tangan)
#
# Seluruh dokumen disimpan di folder storage/ (tidak masuk Git). Dokumen
# kredensial bersifat sensitif sehingga MEDIA_URL sengaja TIDAK disajikan
# secara publik di urls.py; unduhan hanya lewat view aplikasi (tanpa login; lihat README)
# (apps/documents/views.py). Subfolder dibuat otomatis saat upload pertama.
# ---------------------------------------------------------------------------

MEDIA_ROOT = BASE_DIR / "storage"
MEDIA_URL = "/media/"

# Backend penyimpanan dokumen (satu pintu: apps.documents.storage.penyimpanan_dokumen):
#   filesystem (default, localhost) : folder storage/ di atas
#   blob                            : Vercel Blob PRIVATE (deployment demo; filesystem Vercel tidak persisten).
#                                     Membutuhkan BLOB_READ_WRITE_TOKEN milik store private (lihat docs/DEPLOY-VERCEL.md).
DOKUMEN_STORAGE = os.environ.get("DOKUMEN_STORAGE", "filesystem").strip().lower() or "filesystem"
if DOKUMEN_STORAGE not in ("filesystem", "blob"):
    raise ImproperlyConfigured(f"DOKUMEN_STORAGE tidak dikenal: {DOKUMEN_STORAGE!r} (pilihan: filesystem, blob)")

# Batas ukuran satu file dokumen yang diupload (PDF/JPG/JPEG/PNG).
DOKUMEN_UKURAN_MAKS_BYTE = int(os.environ.get("DOKUMEN_UKURAN_MAKS_MB", "10")) * 1024 * 1024

# PDF bertanda tangan (hasil scan formulir 4 halaman setelah ditandatangani manual, Tahap 8).
# Batas ukuran lebih longgar dari dokumen biasa karena scan berwarna/beresolusi tinggi bisa besar.
PDF_BERTANDA_TANGAN_UKURAN_MAKS_BYTE = int(os.environ.get("PDF_BERTANDA_TANGAN_UKURAN_MAKS_MB", "20")) * 1024 * 1024
# Jumlah halaman yang masih wajar untuk formulir 4 halaman; lebih dari ini ditolak (salah pilih file).
PDF_BERTANDA_TANGAN_MAKS_HALAMAN = int(os.environ.get("PDF_BERTANDA_TANGAN_MAKS_HALAMAN", "20"))

# Batas ukuran SATU file PDF export gabungan (formulir + daftar lampiran + seluruh dokumen asli). Di Vercel, unduhan
# melewati Function yang responsnya dibatasi 4,5 MB, jadi default 4 MB; lokal lebih longgar. Melebihi batas -> export
# ditolak dengan pesan jelas (tidak ada lampiran yang dilewati diam-diam). Lihat apps/export_pdf/lampiran.py.
EXPORT_PDF_UKURAN_MAKS_MB = float(os.environ.get("EXPORT_PDF_UKURAN_MAKS_MB", "4" if EM_VERCEL else "25"))


# ---------------------------------------------------------------------------
# Ekstraksi teks / OCR (LOCAL-FIRST)
#
# Semua pemrosesan berjalan di server aplikasi ini: teks digital PDF dibaca dengan
# pypdf; PDF hasil scan dan gambar di-OCR dengan Tesseract (program lokal, atau
# library tesserocr di dalam proses Python pada Vercel). Tidak ada layanan
# cloud/API pihak ketiga. Bila Tesseract tidak tersedia, ekstraksi gagal dengan
# rapi dan admin mengisi data dokumen secara manual.
# ---------------------------------------------------------------------------

# Adapter ekstraksi (diganti ekstraktor palsu pada test).
OCR_EKSTRAKTOR = "apps.ocr.pipeline.EkstraktorLokal"
# Saklar utama: 1 = Tesseract TIDAK dijalankan sama sekali. PDF digital (text layer) tetap dibaca; gambar/PDF scan
# gagal dengan pesan eksplisit dan data diisi/diverifikasi manual. Lokal: 0 (OCR penuh).
OCR_DINONAKTIFKAN = env_bool("OCR_DINONAKTIFKAN", default=False)
# Engine OCR:
#   tesseract-cli : program tesseract yang dipasang terpisah (default localhost; lihat README "OCR lokal").
#   tesserocr     : library Tesseract di dalam proses Python (paket tesserocr, wheel Linux) + data bahasa yang ikut
#                   di-deploy di apps/ocr/tessdata. Default di Vercel, yang tidak menyediakan program tesseract.
OCR_ENGINE = os.environ.get("OCR_ENGINE", "tesserocr" if EM_VERCEL else "tesseract-cli").strip().lower()
if OCR_ENGINE not in ("tesseract-cli", "tesserocr"):
    raise ImproperlyConfigured(f"OCR_ENGINE tidak dikenal: {OCR_ENGINE!r} (pilihan: tesseract-cli, tesserocr)")
# Folder *.traineddata untuk engine tesserocr (ind + eng; lihat apps/ocr/tessdata/README.md).
OCR_TESSDATA_DIR = os.environ.get("OCR_TESSDATA_DIR", "").strip() or str(BASE_DIR / "apps" / "ocr" / "tessdata")
# Path program tesseract bila tidak ada di PATH, mis. C:\Program Files\Tesseract-OCR\tesseract.exe
OCR_TESSERACT_CMD = os.environ.get("OCR_TESSERACT_CMD", "").strip()
# Bahasa Tesseract: ind (Indonesia) + eng; data bahasa harus terpasang.
OCR_TESSERACT_BAHASA = os.environ.get("OCR_TESSERACT_BAHASA", "ind+eng").strip() or "ind+eng"
OCR_TIMEOUT_DETIK = int(os.environ.get("OCR_TIMEOUT_DETIK", "60"))
# Batas waktu TOTAL OCR satu dokumen (detik; 0 = tanpa batas). Di Vercel fungsi dihentikan paksa setelah maxDuration
# (vercel.json: 60 detik) sehingga OCR dihentikan lebih dulu dengan pesan jelas, bukan halaman galat platform dan
# dokumen yang tertahan "Sedang diproses". Halaman yang sudah terbaca tetap disimpan beserta catatan.
OCR_BATAS_WAKTU_TOTAL_DETIK = int(os.environ.get("OCR_BATAS_WAKTU_TOTAL_DETIK", "35" if EM_VERCEL else "0"))
# Hanya halaman awal yang diproses (izin/SIP biasanya 1-3 halaman).
OCR_MAKS_HALAMAN = int(os.environ.get("OCR_MAKS_HALAMAN", "5"))
# Daftar dokter aktif dapat multi-page. Halaman setelah batas ini tidak dibaca dan
# halaman SDM menampilkan peringatan agar dokter di halaman tersebut ditambahkan manual.
OCR_MAKS_HALAMAN_DAFTAR_DOKTER = int(os.environ.get("OCR_MAKS_HALAMAN_DAFTAR_DOKTER", "30"))
OCR_DPI = 300
# Rapikan halaman sebelum OCR: luruskan kemiringan kecil + hapus garis tabel (isi sel tabel tidak hilang).
# Lihat apps/ocr/praproses.py. 0 = kirim gambar apa adanya ke Tesseract (perilaku lama).
OCR_PRAPROSES = env_bool("OCR_PRAPROSES", default=True)
# Text layer PDF dianggap usable bila memuat minimal sekian huruf/angka; bila tidak -> OCR.
OCR_MIN_KARAKTER_TEKS_PDF = 30


# ---------------------------------------------------------------------------
# Template PDF resmi (IMMUTABLE)
#
# File ini dimasukkan manual dan tidak boleh diubah oleh aplikasi. Hash SHA-256
# di bawah adalah referensi integritas file resmi (divalidasi 2026-10-07:
# PDF 1.4, 4 halaman A4, tidak terenkripsi, tanpa field form). Bila file
# tertimpa/berubah, `manage.py check` gagal dengan error documents.E001.
# Hash hanya boleh diganti bila memang ada template resmi versi baru.
# ---------------------------------------------------------------------------

OFFICIAL_PDF_TEMPLATE_PATH = BASE_DIR / "templates" / "official" / "Formulir_Kredensial_PLKK_Rumah_Sakit.pdf"
OFFICIAL_PDF_TEMPLATE_SHA256 = "483cf49d24a07b11c86e3c1087614663716a46f0d01f1e44be61f360fcdabe88"


# ---------------------------------------------------------------------------
# Logging
#
# Saat DEBUG=False (produksi) tanpa ini error 500 tidak muncul di log runtime (handler console Django hanya aktif saat
# DEBUG). Semua ke stderr/stdout (ditangkap Vercel). Pesan aplikasi hanya berisi metadata (tanpa isi dokumen,
# kredensial database, token Blob, atau password).
# ---------------------------------------------------------------------------

if not DEBUG:  # lokal (DEBUG) memakai logging default Django agar output runserver/test tidak berubah
    LOGGING = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"ringkas": {"format": "%(levelname)s %(name)s: %(message)s"}},
        "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "ringkas"}},
        "loggers": {
            "django": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"), "propagate": False},
            "apps": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"), "propagate": False},
        },
    }
