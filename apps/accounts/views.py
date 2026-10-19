"""Halaman masuk (Login Google), callback OAuth, dan keluar. Hanya domain email yang diizinkan yang dapat masuk."""

import logging

import requests
from authlib.integrations.base_client.errors import OAuthError
from django.conf import settings
from django.contrib.auth import login, logout
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from . import oauth

logger = logging.getLogger(__name__)

KUNCI_SESI_NEXT = "login_next"
BACKEND_MODEL = "django.contrib.auth.backends.ModelBackend"

PESAN_DOMAIN_DITOLAK = "Akun ini tidak diizinkan. Masuk memakai email @{domain}."
PESAN_GAGAL = "Proses masuk dengan Google gagal atau dibatalkan. Silakan coba lagi."
PESAN_AKUN_NONAKTIF = "Akun Anda dinonaktifkan. Hubungi administrator."
PESAN_GOOGLE_TIDAK_TERJANGKAU = "Layanan Google tidak dapat dihubungi saat ini. Periksa koneksi internet lalu coba lagi."
PESAN_BELUM_DIKONFIGURASI = "Login Google belum dikonfigurasi. Hubungi administrator."


def _next_aman(request, nilai):
    """Tujuan setelah login hanya path internal yang aman (tolak URL luar/skema lain)."""
    if nilai and url_has_allowed_host_and_scheme(nilai, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nilai
    return reverse("kredensial:dashboard")


def _halaman_masuk(request, status=200, pesan=None, next_url=""):
    konteks = {"pesan": pesan, "next": next_url, "domain": settings.AUTH_DOMAIN_DIIZINKAN, "tombol": _google_siap()}
    return render(request, "accounts/masuk.html", konteks, status=status)


def _google_siap():
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def _hanya_bila_login_aktif():
    """Mode demo (AUTH_WAJIB mati) tidak punya halaman login: rutenya 404 agar tidak tampil halaman 'belum dikonfigurasi'."""
    if not settings.AUTH_WAJIB:
        raise Http404("Login tidak aktif.")


@require_GET
def masuk(request):
    _hanya_bila_login_aktif()
    tujuan = _next_aman(request, request.GET.get("next", ""))
    if request.user.is_authenticated:
        return redirect(tujuan)
    if not _google_siap():
        return _halaman_masuk(request, status=503, pesan=PESAN_BELUM_DIKONFIGURASI)
    return _halaman_masuk(request, next_url=request.GET.get("next", ""))


@require_GET
def google_mulai(request):
    _hanya_bila_login_aktif()
    if not _google_siap():
        return _halaman_masuk(request, status=503, pesan=PESAN_BELUM_DIKONFIGURASI)
    request.session[KUNCI_SESI_NEXT] = _next_aman(request, request.GET.get("next", ""))
    redirect_uri = settings.GOOGLE_OAUTH_REDIRECT_URI or request.build_absolute_uri(reverse("accounts:google_callback"))
    # hd = petunjuk agar Google hanya menampilkan akun domain ini; kepastian tetap dicek di google_callback.
    try:
        return oauth.klien_google().authorize_redirect(request, redirect_uri, hd=settings.AUTH_DOMAIN_DIIZINKAN, prompt="select_account")
    except requests.exceptions.RequestException:
        logger.warning("Google tidak terjangkau saat memulai login.")
        return _halaman_masuk(request, status=502, pesan=PESAN_GOOGLE_TIDAK_TERJANGKAU)


@require_GET
def google_callback(request):
    _hanya_bila_login_aktif()
    if not _google_siap():
        return _halaman_masuk(request, status=503, pesan=PESAN_BELUM_DIKONFIGURASI)
    try:
        token = oauth.klien_google().authorize_access_token(request)
    except OAuthError:
        logger.warning("Callback Google ditolak/gagal diverifikasi.")
        return _halaman_masuk(request, status=400, pesan=PESAN_GAGAL)
    except requests.exceptions.RequestException:
        logger.warning("Google tidak terjangkau saat callback.")
        return _halaman_masuk(request, status=502, pesan=PESAN_GOOGLE_TIDAK_TERJANGKAU)
    userinfo = (token or {}).get("userinfo") or {}
    if not oauth.email_diizinkan(userinfo):
        logger.warning("Login ditolak: email tidak lolos pemeriksaan (domain: %s).", oauth.domain_email(userinfo.get("email")))
        return _halaman_masuk(request, status=403, pesan=PESAN_DOMAIN_DITOLAK.format(domain=settings.AUTH_DOMAIN_DIIZINKAN))
    user = oauth.user_untuk_email(userinfo)
    if user is None:
        return _halaman_masuk(request, status=403, pesan=PESAN_AKUN_NONAKTIF)
    tujuan = request.session.get(KUNCI_SESI_NEXT) or reverse("kredensial:dashboard")
    login(request, user, backend=BACKEND_MODEL)  # login() memutar kunci sesi (cegah session fixation)
    return redirect(_next_aman(request, tujuan))


@require_POST
def keluar(request):
    logout(request)
    return redirect("accounts:masuk" if settings.AUTH_WAJIB else "kredensial:dashboard")
