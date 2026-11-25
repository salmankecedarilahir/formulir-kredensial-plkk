"""Header keamanan untuk SEMUA respons (security-hardening 2026-11-25, kontrol #8, #17).

Middleware ini dipasang PALING LUAR (sebelum SecurityMiddleware) sehingga juga berlaku pada respons yang dibuat lebih awal oleh
middleware lain, mis. halaman 503 mode pemeliharaan (dulu tanpa X-Frame-Options karena XFrameOptionsMiddleware ada di dalam).

- Content-Security-Policy: script hanya dari origin sendiri (tanpa inline/eval), tanpa plugin/objek, tanpa dibingkai situs lain,
  form hanya ke origin sendiri. `style-src 'unsafe-inline'` sengaja dipertahankan (atribut style di beberapa template; risiko CSS
  injection rendah karena autoescape). `blob:` untuk worker/gambar dipakai perakitan ZIP per Kanwil di browser.
- Permissions-Policy: fitur perangkat yang tidak dipakai dimatikan.
- Cross-Origin-Resource-Policy same-origin, X-Frame-Options DENY, X-Content-Type-Options nosniff pada semua respons.
- Cache-Control default `no-store, private` untuk respons non-statis yang belum menetapkan Cache-Control sendiri (data pengajuan
  tidak boleh tersimpan di cache bersama / riwayat browser setelah keluar).

Header yang sudah ditetapkan view (mis. CSP khusus) tidak ditimpa.
"""

from django.conf import settings

CSP_BAWAAN = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self'",
    "worker-src 'self' blob:",
    "frame-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=(), "
    "magnetometer=(), gyroscope=(), accelerometer=(), display-capture=(), interest-cohort=()"
)


def csp():
    nilai = CSP_BAWAAN
    if not settings.DEBUG:
        nilai += "; upgrade-insecure-requests"
    return nilai


class HeaderKeamananMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.awalan_static = "/" + settings.STATIC_URL.lstrip("/")

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Content-Security-Policy", csp())
        response.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.setdefault("X-Frame-Options", "DENY")
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("Referrer-Policy", "same-origin")
        if not request.path_info.startswith(self.awalan_static) and not response.has_header("Cache-Control"):
            response["Cache-Control"] = "no-store, private"
        return response


INT64_MAKS = 2**63 - 1


class BatasIdUrlMiddleware:
    """ID numerik di path URL di luar rentang BIGINT -> 404, bukan HTTP 500 (audit keamanan 2026-11-25, temuan LOW).

    Konverter `<int:...>` Django menerima angka sepanjang apa pun; pada SQLite query dengan nilai > 2^63-1 melempar OverflowError
    (500). Dipasang sebelum middleware lain yang memakai process_view (kepemilikan/RBAC) agar tidak ada query dengan nilai itu.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        from django.http import Http404

        for nilai in (*view_args, *view_kwargs.values()):
            if isinstance(nilai, int) and not isinstance(nilai, bool) and not 0 <= nilai <= INT64_MAKS:
                raise Http404("Tidak ditemukan.")
        return None
