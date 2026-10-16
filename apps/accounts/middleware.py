"""Penjaga login: bila AUTH_WAJIB aktif, semua halaman (termasuk unduhan dokumen/PDF) hanya untuk pengguna yang sudah masuk.

Dikecualikan hanya halaman masuk/callback/keluar (`/akun/`) dan file statis. Bila AUTH_WAJIB mati (mode demo), middleware
tidak melakukan apa pun.
"""

from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse


class LoginDiperlukanMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.AUTH_WAJIB and not request.user.is_authenticated and not self._dikecualikan(request.path):
            url_masuk = reverse("accounts:masuk")
            if request.method == "GET":
                url_masuk += "?" + urlencode({"next": request.get_full_path()})
            return redirect(url_masuk)
        return self.get_response(request)

    @staticmethod
    def _dikecualikan(path):
        return path.startswith(reverse("accounts:masuk").removesuffix("masuk/")) or path.startswith("/" + settings.STATIC_URL.lstrip("/"))
