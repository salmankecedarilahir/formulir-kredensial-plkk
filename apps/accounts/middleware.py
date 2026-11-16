"""Penjaga login: bila AUTH_WAJIB aktif, semua halaman (termasuk unduhan dokumen/PDF) hanya untuk pengguna yang sudah masuk.

Dikecualikan hanya halaman masuk/callback/keluar (`/akun/`) dan file statis. Bila AUTH_WAJIB mati (mode demo), middleware
tidak melakukan apa pun.
"""

from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers
from django.urls import reverse


class LoginDiperlukanMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not settings.AUTH_WAJIB:
            return self.get_response(request)
        if not request.user.is_authenticated and not self._dikecualikan(request.path):
            url_masuk = reverse("accounts:masuk")
            if request.method == "GET":
                url_masuk += "?" + urlencode({"next": request.get_full_path()})
            response = redirect(url_masuk)
        else:
            response = self.get_response(request)
        if not request.path.startswith("/" + settings.STATIC_URL.lstrip("/")):
            # Halaman tidak disimpan cache browser: setelah Keluar, tombol Back tidak menampilkan data lagi.
            add_never_cache_headers(response)
        return response

    @staticmethod
    def _dikecualikan(path):
        return (
            path.startswith(reverse("accounts:masuk").removesuffix("masuk/"))
            or path.startswith("/" + settings.STATIC_URL.lstrip("/"))
            # Dashboard monitoring memakai login dan izin sendiri (apps.monitoring.akses); tanpa pengecualian ini halaman masuknya
            # ikut dialihkan ke login Google bila AUTH_WAJIB aktif. Setiap view di bawah awalan ini WAJIB dilindungi
            # (dijaga test_keamanan.py).
            or path.startswith("/" + settings.MONITORING_URL_PREFIKS + "/")
        )
