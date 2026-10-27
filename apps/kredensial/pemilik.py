"""Kredensial per browser (mode demo tanpa login): tiap browser hanya melihat dan membuka kredensial yang dibuatnya.

Saklar KREDENSIAL_PER_BROWSER_AKTIF, hanya berlaku bila AUTH_WAJIB mati (dengan login, perilaku lama tidak berubah).

- Identitas = token acak 256 bit (`secrets.token_urlsafe(32)`) di cookie `plkk_pemilik` (HttpOnly, SameSite=Lax, Secure di
  luar DEBUG, berlaku `MASA_BERLAKU_HARI` sejak draft terakhir dibuat). Token dibuat saat browser pertama kali membuat
  draft; kunjungan tanpa membuat draft tidak memberi cookie. Bukan sesi Django (mode demo tidak memakai sesi, dan sesi
  login berakhir saat browser ditutup) dan bukan alamat IP.
- Server hanya menyimpan SHA-256 token di `Kredensial.pemilik_browser`; token asli tidak pernah disimpan atau dicatat.
  Cookie berformat salah diabaikan (dianggap browser tanpa identitas).
- Penjaga: SEMUA route `kredensial/<int:pk>/...` (detail, formulir RS/Pratama, simpan, hasil, review, dokumen, unduh, PDF,
  hapus) mengembalikan 404 bila kredensial bukan milik browser ini, termasuk kredensial lama tanpa pemilik (kolom kosong):
  tidak ada yang dapat membukanya lewat ID. Objek turunan (dokumen, kandidat, export) sudah dibatasi ke kredensial di URL.
- Dashboard hanya memuat kredensial milik browser ini (filter di query server, bukan JavaScript).

BUKAN autentikasi: siapa pun yang memegang cookie (komputer bersama, cookie disalin) dapat membuka kredensial browser itu.
Cookie dihapus / berganti browser atau perangkat / mode penyamaran ditutup = kredensial lama tidak dapat dibuka lagi dari
browser itu (data tetap tersimpan di server).
"""

import hashlib
import re
import secrets

from django.conf import settings
from django.http import Http404
from django.utils.cache import add_never_cache_headers, patch_vary_headers

NAMA_COOKIE = "plkk_pemilik"
MASA_BERLAKU_HARI = 180
_FORMAT_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")  # keluaran token_urlsafe(32)
PREFIKS_ROUTE = "kredensial/<int:pk>/"


def fitur_aktif():
    return bool(settings.KREDENSIAL_PER_BROWSER_AKTIF) and not settings.AUTH_WAJIB


def hash_token(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def pemilik(request):
    """SHA-256 identitas browser ini, atau None bila belum punya (cookie tidak ada / formatnya salah)."""
    return getattr(request, "_pemilik_browser", None)


def pastikan_pemilik(request):
    """Identitas browser ini; dibuat (dan cookie dipasang pada respons) bila belum ada. Dipanggil saat membuat draft."""
    if request._pemilik_browser is None:
        token = secrets.token_urlsafe(32)
        request._pemilik_browser = hash_token(token)
        request._token_baru = token
    request._perpanjang_cookie = True
    return request._pemilik_browser


def milik(queryset, request):
    """Batasi queryset Kredensial ke milik browser ini (kosong bila belum punya identitas)."""
    h = pemilik(request)
    return queryset.filter(pemilik_browser=h) if h else queryset.none()


def boleh_dibuka(request, kredensial):
    """Kredensial ini boleh ditautkan/dibuka oleh request ini (selalu True bila fitur mati)."""
    return not fitur_aktif() or (kredensial.pemilik_browser is not None and kredensial.pemilik_browser == pemilik(request))


class PemilikBrowserMiddleware:
    """Membaca cookie identitas, menjaga route kredensial/<pk>/..., memasang/memperpanjang cookie. Diam bila fitur mati."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        aktif = fitur_aktif()
        request._pemilik_browser = None
        request._token_baru = None
        request._perpanjang_cookie = False
        if aktif:
            token = request.COOKIES.get(NAMA_COOKIE, "")
            request._pemilik_browser = hash_token(token) if _FORMAT_TOKEN.fullmatch(token) else None
        response = self.get_response(request)
        if not aktif:
            return response
        token = request._token_baru or (request.COOKIES.get(NAMA_COOKIE) if request._perpanjang_cookie else None)
        if token and _FORMAT_TOKEN.fullmatch(token):
            response.set_cookie(
                NAMA_COOKIE, token, max_age=MASA_BERLAKU_HARI * 24 * 3600, httponly=True, samesite="Lax",
                secure=not settings.DEBUG,
            )
        # Isi halaman berbeda per browser: jangan disimpan cache bersama (CDN) maupun cache browser.
        if not request.path.startswith("/" + settings.STATIC_URL.lstrip("/")):
            patch_vary_headers(response, ["Cookie"])
            add_never_cache_headers(response)
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not fitur_aktif():
            return None
        match = request.resolver_match
        if match is None or not match.route.startswith(PREFIKS_ROUTE):
            return None
        from .models import Kredensial

        h = pemilik(request)
        if not h or not Kredensial.objects.filter(pk=view_kwargs.get("pk"), pemilik_browser=h).exists():
            raise Http404("Kredensial tidak ditemukan.")  # sama dengan ID yang tidak ada: kepemilikan tidak dibocorkan
        return None
