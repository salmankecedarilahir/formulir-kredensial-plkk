"""Mode pemeliharaan (saklar `PLKK_MAINTENANCE_MODE`, default False) untuk persiapan migrasi layanan.

Saat saklar mati: middleware tidak melakukan apa pun dan rute /pemeliharaan/ menjawab 404.

Saat saklar hidup (diputuskan di SERVER pada setiap request, tidak bergantung pada JavaScript):
- Selalu boleh: file statis, health check `/sehat/`, halaman/masuk/keluar pemeliharaan, serta halaman masuk dan keluar
  Monitoring (`/<prefiks>/masuk/`, `/<prefiks>/keluar/`). Semua POST tetap melewati CSRF dan autentikasi Django biasa.
- Akun yang boleh melewati pemeliharaan (satu-satunya): login lewat sesi Django, aktif, username PERSIS salah satu dari
  `PLKK_MAINTENANCE_AKUN` (default hanya `plkkmonitor`; bukan pencocokan awalan/huruf besar-kecil), dan memegang izin
  eksplisit `monitoring.akses_monitoring`. Superuser tidak mendapat pengecualian. Tidak ada izin/akun yang dibuat atau diubah.
- Akun itu boleh membuka (a) Monitoring Nasional dan (b) aplikasi Kredensialing PLKK (dashboard, formulir RS / Pratama /
  Faskes Baru / PLKB, simpan, unggah lampiran, Export PDF) seperti sebelum pemeliharaan.
  (a) Rute Monitoring: metode aman (GET/HEAD/OPTIONS) dan POST ekspor (`ekspor/mulai/`, `download-semua-formulir/mulai/`,
      `ekspor/lapor/`); Hapus Draft / Pulihkan di Monitoring tetap ditolak. View Monitoring memeriksa izinnya sendiri.
  (b) Rute aplikasi: HANYA rute bernama dalam `NAMESPACE_APLIKASI` (+ dua API pemilih faskes). Penghapusan pengajuan
      (`kredensial:hapus`), pengelolaan klasifikasi faskes, `/akun/`, `/admin/`, dan rute lain apa pun ditolak (default-deny).
      Kepemilikan per browser (cookie `plkk_pemilik`) dan seluruh pemeriksaan view tetap berlaku; aktor audit = plkkmonitor.
- Sesi administrator: batas diam dan batas mutlak Monitoring (`MONITORING_IDLE_MENIT`, `MONITORING_SESI_MAKS_JAM`) berlaku juga di
  aplikasi. Sesi yang lewat batas TIDAK memberi akses (pengguna di-logout, 503 "Sesi administrator berakhir"); aplikasi yang sedang
  dibuka menjaga sesi tetap hidup selama pengguna aktif (`/pemeliharaan/ping/`) dan menyalin isian ke penyimpanan sesi browser
  agar dapat dipulihkan setelah masuk ulang (`static/js/pemeliharaan_sesi.js`). Setelah masuk ulang pengguna kembali ke halaman asal
  (parameter `next` yang divalidasi: hanya rute aplikasi pada daftar di atas).
- Selain itu SEMUA request (anonim, cookie pemilik cabang/faskes, akun lain, sesi lama, autosave, upload, submit, unduhan
  dokumen, API) dijawab 503 + halaman pemeliharaan (atau JSON untuk klien JSON) TANPA menjalankan view apa pun.
- Respons pemeliharaan: Cache-Control no-store/private, Vary: Cookie, noindex, Retry-After. Identitas yang ditampilkan hanya
  username akun yang sedang login (di-escape template), tidak pernah token/sesi.

Mematikan: setel PLKK_MAINTENANCE_MODE=False lalu redeploy (atau rollback ke deployment sebelum saklar dinyalakan).
"""

import logging
import posixpath
import time
from urllib.parse import quote, urlsplit

from django.conf import settings

from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils.cache import add_never_cache_headers, patch_cache_control, patch_vary_headers
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

logger = logging.getLogger(__name__)

METODE_AMAN = frozenset({"GET", "HEAD", "OPTIONS"})
# Hanya path persis ini (bukan awalan): path lain di bawah /pemeliharaan/ diperlakukan seperti halaman aplikasi lain.
JALUR_PEMELIHARAAN = frozenset({"/pemeliharaan/", "/pemeliharaan/masuk/", "/pemeliharaan/keluar/", "/pemeliharaan/ganti-akun/",
                                "/pemeliharaan/ping/"})
JALUR_SEHAT = "/sehat/"
# Sub-jalur Monitoring (relatif terhadap awalan) yang boleh dibuka siapa pun: halaman masuk dan keluar.
MONITORING_PUBLIK = frozenset({"masuk/", "keluar/"})
# Sub-jalur Monitoring yang boleh menerima POST dari akun allowlist: ekspor hanya menulis audit/inventaris, bukan pengajuan.
MONITORING_POST_ALLOWLIST = frozenset({"ekspor/mulai/", "download-semua-formulir/mulai/", "ekspor/lapor/"})
# Aplikasi Kredensialing PLKK yang dibuka untuk akun allowlist: namespace URL (seluruh rute di dalamnya) + rute tunggal.
# Daftar ini SENGAJA eksplisit: namespace/rute baru otomatis ditolak (default-deny) sampai ditambahkan di sini dan di
# test_rute_aplikasi_sesuai_daftar_emas (apps/core/tests/test_pemeliharaan_admin.py).
NAMESPACE_APLIKASI = frozenset({"kredensial", "pratama", "documents", "sdm", "sarpras", "aspek_lainnya", "export_pdf", "plkb"})
RUTE_APLIKASI_TUNGGAL = frozenset({"faskes:api_kantor", "faskes:api_faskes"})  # data pemilih kantor/faskes (hanya baca)
# Dikecualikan walau namespace-nya diizinkan: menghapus pengajuan bukan bagian dari izin pemeliharaan.
RUTE_APLIKASI_DITOLAK = frozenset({"kredensial:hapus"})
SEGARKAN_AKTIVITAS_DETIK = 60
RETRY_AFTER_DETIK = "3600"
PESAN_JSON = "Sistem sedang dalam pemeliharaan internal. Akses sementara dibatasi."


def aktif():
    """Mode pemeliharaan berlaku: saklar PLKK_MAINTENANCE_MODE, ATAU Production tanpa login yang belum diizinkan eksplisit.

    Gerbang kedua (settings.PLKK_TERTUTUP_TANPA_LOGIN, audit keamanan 2026-11-25) mencegah aplikasi utama terbuka untuk publik
    tanpa autentikasi hanya karena saklar pemeliharaan dimatikan: tanpa AUTH_WAJIB (SSO) dan tanpa PLKK_IZINKAN_TANPA_LOGIN,
    Production tetap tertutup kecuali untuk akun allowlist.
    """
    return bool(settings.PLKK_MAINTENANCE_MODE) or bool(getattr(settings, "PLKK_TERTUTUP_TANPA_LOGIN", False))


def akun_diizinkan(user):
    """Akun allowlist: login (sesi Django), aktif, username persis di daftar, dan izin monitoring eksplisit."""
    if user is None or not user.is_authenticated or not user.is_active:
        return False
    if user.get_username() not in tuple(settings.PLKK_MAINTENANCE_AKUN):
        return False
    from apps.monitoring.akses import punya_izin  # impor malas: hindari siklus impor saat settings dimuat

    return punya_izin(user)


def _jalur_kanonik(path):
    """True bila path tidak memuat segmen '.'/'..', backslash, garis miring ganda, atau karakter ter-encode '%'.

    Tidak ada rute aplikasi yang memuat '%'. Di Vercel PATH_INFO diteruskan TANPA decode (mis. `..%2f` tetap literal),
    jadi '%' ditolak seluruhnya agar tidak ada bypass lewat penulisan URL di runtime mana pun.
    """
    if "\\" in path or "//" in path or "\x00" in path or "%" in path:
        return False
    normal = posixpath.normpath(path)
    return normal == path.rstrip("/") or normal + "/" == path or path == "/"


def rute_aplikasi_diizinkan(path):
    """True bila path adalah rute aplikasi Kredensialing yang dibuka untuk akun allowlist (default-deny; lihat konstanta)."""
    try:
        cocok = resolve(path)
    except Resolver404:
        return False
    nama = f"{cocok.namespace}:{cocok.url_name}"
    if nama in RUTE_APLIKASI_DITOLAK:
        return False
    return cocok.namespace in NAMESPACE_APLIKASI or nama in RUTE_APLIKASI_TUNGGAL


def _segarkan_aktivitas(request):
    """Aktivitas di aplikasi menyegarkan jam diam Monitoring (akun yang sama); tulis sesi paling sering 1x/menit."""
    from apps.monitoring.akses import KUNCI_AKTIVITAS  # impor malas (siklus impor saat settings dimuat)

    sekarang = time.time()
    if sekarang - request.session.get(KUNCI_AKTIVITAS, 0) >= SEGARKAN_AKTIVITAS_DETIK:
        request.session[KUNCI_AKTIVITAS] = sekarang


def _tujuan_setelah_masuk(request):
    """Tujuan setelah masuk: halaman aplikasi sebelumnya (parameter `next`) bila aman, selain itu halaman utama.

    `next` hanya diterima bila berupa path relatif satu-host, kanonik, dan rute aplikasi pada daftar yang dibuka untuk akun
    allowlist (bukan Monitoring, bukan hapus pengajuan, bukan alamat luar).
    """
    bawaan = reverse("kredensial:dashboard")
    nilai = (request.POST.get("next") or request.GET.get("next") or "").strip()
    if not nilai or len(nilai) > 300 or not nilai.startswith("/") or nilai.startswith("//") or "\\" in nilai:
        return bawaan
    if not url_has_allowed_host_and_scheme(nilai, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return bawaan
    path = urlsplit(nilai).path
    if not _jalur_kanonik(path) or not rute_aplikasi_diizinkan(path):
        return bawaan
    return nilai


def _path_asal(request):
    """Halaman aplikasi tempat pengguna berada: path request (GET) atau path Referer sehaluan (POST); None bila tak aman."""
    path = request.path_info
    if request.method == "POST":
        asal = urlsplit(request.META.get("HTTP_REFERER", ""))
        path = asal.path if asal.netloc == request.get_host() else ""
    return path if path and _jalur_kanonik(path) and rute_aplikasi_diizinkan(path) else None


def _url_masuk(request):
    """Tautan Masuk pada halaman pemeliharaan; membawa halaman asal (hanya rute aplikasi) agar pengguna kembali ke sana."""
    dasar = reverse("pemeliharaan:masuk")
    asal = _path_asal(request)
    return f"{dasar}?next={quote(asal, safe='/')}" if asal else dasar


def _boleh_lewat(request):
    path = request.path_info
    if not _jalur_kanonik(path):
        return False
    static = "/" + settings.STATIC_URL.lstrip("/")
    if path.startswith(static) or path == JALUR_SEHAT or path in JALUR_PEMELIHARAAN:
        return True
    awalan = f"/{settings.MONITORING_URL_PREFIKS}/"
    if path.startswith(awalan):
        sisa = path[len(awalan):]
        if sisa in MONITORING_PUBLIK:
            return True
        if not akun_diizinkan(request.user):
            return False
        return request.method in METODE_AMAN or (request.method == "POST" and sisa in MONITORING_POST_ALLOWLIST)
    # Aplikasi Kredensialing: hanya akun allowlist, hanya rute dalam daftar eksplisit, semua metode (CSRF/view tetap berlaku).
    if not akun_diizinkan(request.user) or not rute_aplikasi_diizinkan(path):
        return False
    from apps.monitoring.akses import sesi_kedaluwarsa  # impor malas (siklus impor saat settings dimuat)

    if sesi_kedaluwarsa(request):  # lewat batas diam/mutlak: tanpa akses sampai masuk ulang (view tidak dijalankan)
        from apps.monitoring import autentikasi
        from apps.monitoring.models import LogAutentikasi

        autentikasi.sesi_berakhir(request, LogAutentikasi.PINTU_PEMELIHARAAN)
        request._pemeliharaan_sesi_habis = True
        return False
    request._pemeliharaan_admin = True  # dibaca context processor: nav menampilkan tautan Monitoring + Keluar pemeliharaan
    _segarkan_aktivitas(request)
    return True


def amankan(response):
    add_never_cache_headers(response)
    patch_cache_control(response, private=True, no_store=True)
    patch_vary_headers(response, ["Cookie"])
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return response


def _ingin_json(request):
    terima = request.headers.get("Accept", "")
    return (request.headers.get("X-Requested-With") == "XMLHttpRequest"
            or ("application/json" in terima and "text/html" not in terima))


def respons_pemeliharaan(request, status=503):
    sesi_habis = getattr(request, "_pemeliharaan_sesi_habis", False)
    if _ingin_json(request):
        isi = {"galat": "PEMELIHARAAN", "pesan": PESAN_JSON}
        if sesi_habis:
            isi["sesi"] = "BERAKHIR"
        response = JsonResponse(isi, status=status)
    else:
        response = render(request, "pemeliharaan/halaman.html", {
            "akun": request.user if request.user.is_authenticated else None,
            "boleh_akses": akun_diizinkan(request.user),
            "sesi_habis": sesi_habis,
            "tandai_pulih": _jalur_kanonik(request.path_info) and rute_aplikasi_diizinkan(request.path_info),
            "url_masuk": _url_masuk(request),
        }, status=status)
    response["Retry-After"] = RETRY_AFTER_DETIK
    return amankan(response)


class PemeliharaanMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not aktif():
            return self.get_response(request)
        if _boleh_lewat(request):
            response = self.get_response(request)
            if not request.path_info.startswith("/" + settings.STATIC_URL.lstrip("/")):
                patch_vary_headers(response, ["Cookie"])
            if getattr(request, "_pemeliharaan_admin", False):
                add_never_cache_headers(response)  # halaman aplikasi untuk plkkmonitor tidak boleh disimpan cache bersama/browser
            return response
        if request.method not in METODE_AMAN:
            logger.info("Pemeliharaan: request %s ditolak (akun %s).", request.method,
                        request.user.pk if request.user.is_authenticated else "anonim")
        return respons_pemeliharaan(request)


# ---------------------------------------------------------------------------
# View pemeliharaan (hanya ada saat saklar hidup; selain itu 404)
# ---------------------------------------------------------------------------


def _wajib_aktif():
    if not aktif():
        raise Http404


@require_http_methods(["GET", "HEAD"])
def halaman(request):
    _wajib_aktif()
    return respons_pemeliharaan(request)


PESAN_GAGAL_MASUK = "Username atau password salah, atau akun tidak memiliki akses selama pemeliharaan."


@sensitive_post_parameters("password")
@require_http_methods(["GET", "HEAD", "POST"])
def masuk(request):
    """Masuk selama pemeliharaan, memakai pembatas, form, dan sesi yang sama dengan halaman masuk Monitoring.

    Setelah masuk, akun diarahkan ke halaman utama Kredensialing PLKK, atau kembali ke halaman aplikasi asalnya bila parameter
    `next` aman (Monitoring Nasional tetap dapat dibuka dengan sesi yang sama). Hanya akun allowlist yang dapat masuk di sini; kegagalan apa pun memakai satu pesan yang sama (tanpa enumerasi akun).
    Halaman ini tidak menautkan/menampilkan awalan URL Monitoring kepada pengunjung yang belum masuk.
    """
    _wajib_aktif()
    from apps.monitoring import autentikasi
    from apps.monitoring.akses import sesi_kedaluwarsa
    from apps.monitoring.forms import FormMasuk
    from apps.monitoring.models import LogAutentikasi

    tujuan = _tujuan_setelah_masuk(request)
    if akun_diizinkan(request.user) and not sesi_kedaluwarsa(request):
        return amankan(redirect(tujuan))
    konteks = {"form": FormMasuk(), "next": tujuan if tujuan != reverse("kredensial:dashboard") else ""}
    status = 200
    if request.method == "POST":
        # Alur yang sama dengan Monitoring: pembatas klien + akun, audit LogAutentikasi (masuk berhasil wajib tercatat).
        hasil = autentikasi.proses_masuk(request, pintu=LogAutentikasi.PINTU_PEMELIHARAAN, boleh=akun_diizinkan,
                                         label="pemeliharaan")
        if hasil.user is not None:
            return amankan(redirect(tujuan))
        konteks["pesan_tolak"], status = hasil.pesan or PESAN_GAGAL_MASUK, hasil.status
    return amankan(render(request, "pemeliharaan/masuk.html", konteks, status=status))


@require_POST
def keluar(request):
    _wajib_aktif()
    from apps.monitoring import autentikasi
    from apps.monitoring.models import LogAutentikasi

    autentikasi.keluar(request, LogAutentikasi.PINTU_PEMELIHARAAN)  # flush sesi di server, bukan sekadar cookie
    return amankan(redirect("pemeliharaan:halaman"))


@require_POST
def ganti_akun(request):
    _wajib_aktif()
    from apps.monitoring import autentikasi
    from apps.monitoring.models import LogAutentikasi

    autentikasi.keluar(request, LogAutentikasi.PINTU_PEMELIHARAAN)
    return amankan(redirect("pemeliharaan:masuk"))


@require_POST
def ping(request):
    """Jaga sesi administrator tetap hidup selama pengguna aktif di aplikasi (dipanggil dari static/js/pemeliharaan_sesi.js).

    200 bila sesi masih sah (jam diam disegarkan); 401 bila tidak ada sesi sah/sudah lewat batas (pengguna di-logout). Hanya POST
    ber-CSRF; tidak mengubah data selain penanda waktu sesi.
    """
    _wajib_aktif()
    from apps.monitoring.akses import KUNCI_AKTIVITAS, sesi_kedaluwarsa

    if akun_diizinkan(request.user):
        if not sesi_kedaluwarsa(request):
            request.session[KUNCI_AKTIVITAS] = time.time()
            return amankan(JsonResponse({"ok": True}))
        from apps.monitoring import autentikasi
        from apps.monitoring.models import LogAutentikasi

        autentikasi.sesi_berakhir(request, LogAutentikasi.PINTU_PEMELIHARAAN)
    return amankan(JsonResponse({"galat": "SESI_BERAKHIR"}, status=401))


@require_http_methods(["GET", "HEAD"])
def sehat(request):
    """Health check tanpa data dan tanpa query database (selalu tersedia, juga selama pemeliharaan)."""
    response = JsonResponse({"status": "ok"})
    add_never_cache_headers(response)
    return response
