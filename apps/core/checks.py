"""System check keamanan deployment (audit keamanan 2026-11-25). Dijalankan `manage.py check --deploy` (CI security workflow).

core.W001  server non-Vercel dengan DEBUG mati mempercayai header IP dari klien (DJANGO_IP_KLIEN_HEADER kosong).
core.W002  Production Vercel dibuka publik TANPA login (PLKK_IZINKAN_TANPA_LOGIN=True dan AUTH_WAJIB mati).
core.W003  login SSO aktif tanpa RBAC Kanwil/KC: setiap akun login melihat SEMUA pengajuan nasional.
core.W004  Preview Vercel dinyatakan terisolasi (PLKK_PREVIEW_DATA_TERISOLASI) -> pastikan env DB/Blob Preview memang bukan Production.
"""

from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def check_keamanan_plkk(app_configs, **kwargs):
    hasil = []
    if not settings.EM_VERCEL and not settings.DEBUG and not settings.IP_KLIEN_HEADER:
        hasil.append(Warning(
            "DJANGO_IP_KLIEN_HEADER kosong di luar Vercel: header X-Real-IP/X-Forwarded-For dari klien dipercaya, sehingga "
            "pembatas percobaan login/PIN dapat dilewati dengan memalsukan header.",
            hint="Setel DJANGO_IP_KLIEN_HEADER=X-Real-IP (Nginx menimpa header itu) atau REMOTE_ADDR.", id="core.W001"))
    if settings.EM_VERCEL and settings.VERCEL_ENV == "production" and not settings.AUTH_WAJIB and settings.PLKK_IZINKAN_TANPA_LOGIN:
        hasil.append(Warning(
            "Production dibuka untuk publik tanpa login (PLKK_IZINKAN_TANPA_LOGIN=True, AUTH_WAJIB=False).",
            hint="Aktifkan SSO (AUTH_WAJIB=True) + RBAC_CABANG_AKTIF sebelum membuka akses kantor cabang.", id="core.W002"))
    if settings.AUTH_WAJIB and not settings.RBAC_CABANG_AKTIF:
        hasil.append(Warning(
            "AUTH_WAJIB aktif tanpa RBAC_CABANG_AKTIF: setiap akun domain yang login dapat membuka semua pengajuan nasional.",
            hint="Aktifkan RBAC_CABANG_AKTIF dan tetapkan penugasan (manage.py kelola_penugasan).", id="core.W003"))
    if settings.EM_VERCEL and settings.VERCEL_ENV == "preview" and settings.PLKK_PREVIEW_DATA_TERISOLASI:
        hasil.append(Warning(
            "Preview dinyatakan memakai data terisolasi; pemeliharaan otomatis Preview dimatikan.",
            hint="Pastikan DATABASE_URL/BLOB_READ_WRITE_TOKEN target Preview bukan milik Production.", id="core.W004"))
    return hasil
