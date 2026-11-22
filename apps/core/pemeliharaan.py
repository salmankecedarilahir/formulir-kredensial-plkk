"""Mode pemeliharaan (saklar `PLKK_MAINTENANCE_MODE`, default False) untuk persiapan migrasi layanan.

Saat saklar mati: middleware tidak melakukan apa pun dan rute /pemeliharaan/ menjawab 404.

Saat saklar hidup (diputuskan di SERVER pada setiap request, tidak bergantung pada JavaScript):
- Selalu boleh: file statis, health check `/sehat/`, halaman/masuk/keluar pemeliharaan, serta halaman masuk dan keluar
  Monitoring (`/<prefiks>/masuk/`, `/<prefiks>/keluar/`). Semua POST tetap melewati CSRF dan autentikasi Django biasa.
- Rute Monitoring lainnya hanya untuk akun yang (1) login lewat sesi Django, (2) aktif, (3) username PERSIS salah satu dari
  `PLKK_MAINTENANCE_AKUN` (default hanya `plkkmonitor`; bukan pencocokan awalan/huruf besar-kecil), dan (4) memegang izin
  eksplisit `monitoring.akses_monitoring`. Superuser tidak mendapat pengecualian. View Monitoring tetap memeriksa izinnya
  sendiri (sesi idle, izin ekspor, izin kelola draft) seperti biasa.
- Bahkan untuk akun allowlist, request tulis Monitoring yang mengubah data (Hapus Draft / Pulihkan) ditolak; yang lolos hanya
  metode aman (GET/HEAD/OPTIONS) dan POST ekspor (`ekspor/mulai/`, `download-semua-formulir/mulai/`, `ekspor/lapor/`) yang hanya menulis audit/inventaris ekspor.
- Selain itu SEMUA request (anonim, cookie pemilik cabang/faskes, akun lain, sesi lama, autosave, upload, submit, unduhan
  dokumen, API) dijawab 503 + halaman pemeliharaan (atau JSON untuk klien JSON) TANPA menjalankan view apa pun.
- Respons pemeliharaan: Cache-Control no-store/private, Vary: Cookie, noindex, Retry-After. Identitas yang ditampilkan hanya
  username akun yang sedang login (di-escape template), tidak pernah token/sesi.

Mematikan: setel PLKK_MAINTENANCE_MODE=False lalu redeploy (atau rollback ke deployment sebelum saklar dinyalakan).
"""

import logging
import posixpath

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.utils.cache import add_never_cache_headers, patch_cache_control, patch_vary_headers
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

logger = logging.getLogger(__name__)

METODE_AMAN = frozenset({"GET", "HEAD", "OPTIONS"})
# Hanya path persis ini (bukan awalan): path lain di bawah /pemeliharaan/ diperlakukan seperti halaman aplikasi lain.
JALUR_PEMELIHARAAN = frozenset({"/pemeliharaan/", "/pemeliharaan/masuk/", "/pemeliharaan/keluar/", "/pemeliharaan/ganti-akun/"})
JALUR_SEHAT = "/sehat/"
# Sub-jalur Monitoring (relatif terhadap awalan) yang boleh dibuka siapa pun: halaman masuk dan keluar.
MONITORING_PUBLIK = frozenset({"masuk/", "keluar/"})
# Sub-jalur Monitoring yang boleh menerima POST dari akun allowlist: ekspor hanya menulis audit/inventaris, bukan pengajuan.
MONITORING_POST_ALLOWLIST = frozenset({"ekspor/mulai/", "download-semua-formulir/mulai/", "ekspor/lapor/"})
RETRY_AFTER_DETIK = "3600"
PESAN_JSON = "Sistem sedang dalam pemeliharaan internal. Akses sementara dibatasi."


def aktif():
    return bool(settings.PLKK_MAINTENANCE_MODE)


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


def _boleh_lewat(request):
    path = request.path_info
    if not _jalur_kanonik(path):
        return False
    static = "/" + settings.STATIC_URL.lstrip("/")
    if path.startswith(static) or path == JALUR_SEHAT or path in JALUR_PEMELIHARAAN:
        return True
    awalan = f"/{settings.MONITORING_URL_PREFIKS}/"
    if not path.startswith(awalan):
        return False
    sisa = path[len(awalan):]
    if sisa in MONITORING_PUBLIK:
        return True
    if not akun_diizinkan(request.user):
        return False
    return request.method in METODE_AMAN or (request.method == "POST" and sisa in MONITORING_POST_ALLOWLIST)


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
    if _ingin_json(request):
        response = JsonResponse({"galat": "PEMELIHARAAN", "pesan": PESAN_JSON}, status=status)
    else:
        response = render(request, "pemeliharaan/halaman.html", {
            "akun": request.user if request.user.is_authenticated else None,
            "boleh_monitoring": akun_diizinkan(request.user),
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

    Hanya akun allowlist yang dapat masuk di sini; kegagalan apa pun memakai satu pesan yang sama (tanpa enumerasi akun).
    Halaman ini tidak menautkan/menampilkan awalan URL Monitoring kepada pengunjung yang belum masuk.
    """
    _wajib_aktif()
    from apps.monitoring import pembatas
    from apps.monitoring.akses import mulai_sesi, sesi_kedaluwarsa
    from apps.monitoring.forms import FormMasuk

    if akun_diizinkan(request.user) and not sesi_kedaluwarsa(request):
        return amankan(redirect("monitoring:dashboard"))
    konteks = {"form": FormMasuk()}
    status = 200
    if request.method == "POST":
        hasil = pembatas.catat_percobaan(request)
        if not hasil.diizinkan:
            konteks["pesan_tolak"], status = hasil.pesan, hasil.status
        else:
            form = FormMasuk(request.POST)
            user = None
            if form.is_valid():
                user = authenticate(request, username=form.cleaned_data["username"], password=form.cleaned_data["password"])
            if user is not None and akun_diizinkan(user):
                login(request, user)  # memutar kunci sesi (cegah session fixation)
                mulai_sesi(request)
                pembatas.hapus_percobaan(hasil.percobaan_pk)
                logger.info("Login pemeliharaan berhasil (akun %s, klien %s).", user.pk, hasil.jejak)
                return amankan(redirect("monitoring:dashboard"))
            logger.warning("Login pemeliharaan gagal (klien %s).", hasil.jejak)
            konteks["pesan_tolak"] = PESAN_GAGAL_MASUK
    return amankan(render(request, "pemeliharaan/masuk.html", konteks, status=status))


@require_POST
def keluar(request):
    _wajib_aktif()
    logout(request)  # flush sesi di server, bukan sekadar cookie
    return amankan(redirect("pemeliharaan:halaman"))


@require_POST
def ganti_akun(request):
    _wajib_aktif()
    logout(request)
    return amankan(redirect("pemeliharaan:masuk"))


@require_http_methods(["GET", "HEAD"])
def sehat(request):
    """Health check tanpa data dan tanpa query database (selalu tersedia, juga selama pemeliharaan)."""
    response = JsonResponse({"status": "ok"})
    add_never_cache_headers(response)
    return response
