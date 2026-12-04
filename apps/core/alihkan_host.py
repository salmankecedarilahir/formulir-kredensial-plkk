"""Alihkan alias ``*.vercel.app`` Production ke domain kustom, bukan 400 Bad Request.

Alias vercel.app project tetap meneruskan request ke Django, tetapi hostnya tidak ada di ``ALLOWED_HOSTS`` sehingga
Django menjawab 400 (DisallowedHost). Link lama yang masih beredar jadi tampak "rusak". Middleware ini mengalihkan
GET/HEAD ke domain utama dengan path dan query yang sama, sehingga semua pengguna berada di satu hostname (cookie
``plkk_pemilik`` berlaku per hostname).

Pengaman:
- hanya di Vercel Production (Preview dan lokal tidak pernah dialihkan);
- tujuan hanya dari ``VERCEL_PROJECT_PRODUCTION_URL`` (diisi Vercel, bukan dari request), jadi bukan open redirect;
- hanya host berakhiran ``.vercel.app`` yang TIDAK diizinkan ``ALLOWED_HOSTS``; host yang sah tidak disentuh;
- tujuan yang sendiri berupa ``*.vercel.app`` diabaikan (tidak ada domain kustom -> tidak ada yang dialihkan);
- method selain GET/HEAD tidak dialihkan (tetap 400), agar tidak ada POST yang berpindah host diam-diam.

Harus berada SEBELUM CommonMiddleware, yang memanggil ``get_host()`` dan melempar DisallowedHost.
"""

import os
from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponseRedirect
from django.http.request import validate_host

SUFIKS_VERCEL = ".vercel.app"


def _host_tujuan(environ):
    nilai = (environ.get("VERCEL_PROJECT_PRODUCTION_URL") or "").strip()
    if "://" in nilai:
        nilai = urlsplit(nilai).netloc
    nilai = nilai.strip("/").lower()
    if not nilai or nilai.endswith(SUFIKS_VERCEL) or "/" in nilai or "@" in nilai or " " in nilai:
        return ""
    return nilai


class AlihkanHostVercelMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tujuan = self._tujuan(request)
        if tujuan:
            return HttpResponseRedirect(f"https://{tujuan}{request.get_full_path()}")
        return self.get_response(request)

    @staticmethod
    def _tujuan(request):
        if request.method not in ("GET", "HEAD"):
            return ""
        environ = os.environ
        if not environ.get("VERCEL") or environ.get("VERCEL_ENV") != "production":
            return ""
        # Jangan memakai request.get_host(): itu melempar DisallowedHost untuk host yang justru ingin kita tangani.
        host = (request.META.get("HTTP_HOST") or "").split(":")[0].strip().lower()
        if not host.endswith(SUFIKS_VERCEL) or validate_host(host, settings.ALLOWED_HOSTS):
            return ""
        return _host_tujuan(environ)
