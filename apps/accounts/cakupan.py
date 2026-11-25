"""RBAC Kanwil / Kantor Cabang untuk aplikasi Kredensialing (audit keamanan 2026-11-25, kontrol #6/#21).

Aktif hanya bila settings.RBAC_CABANG_AKTIF DAN settings.AUTH_WAJIB (login SSO). Saat mati, modul ini diam sepenuhnya (perilaku
lama: tanpa login -> kepemilikan per browser; dengan login tanpa RBAC -> semua pengajuan terbuka untuk semua akun login, yang
SENGAJA tidak boleh dipakai untuk membuka akses kantor cabang).

Aturan (default-deny, diperiksa di server untuk setiap request):
- Pengguna login tanpa PenugasanAkses aktif -> 403 di semua rute aplikasi (namespace di NAMESPACE_APLIKASI + API pemilih faskes).
- Rute `kredensial/<pk>/...` dan `plkb/<uuid>/...`: objek di luar cakupan LIHAT -> 404 (keberadaan tidak dibocorkan); di dalam cakupan
  lihat tetapi di luar cakupan TULIS dan metode bukan GET/HEAD/OPTIONS -> 403.
- Membuat pengajuan (`kredensial:baru`, `plkb:baru` POST) hanya peran KC; kantor/faskes yang dipilih diperiksa view
  (`pastikan_boleh_tulis_kantor`) sehingga POST manual untuk kantor lain ditolak.
- Dashboard dan API pemilih difilter di query server (bukan JavaScript).
- Objek turunan (dokumen, export, kandidat dokter) sudah dibatasi ke pengajuan di URL oleh view masing-masing.
"""

from dataclasses import dataclass
from typing import Optional

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render

METODE_AMAN = frozenset({"GET", "HEAD", "OPTIONS"})
NAMESPACE_APLIKASI = frozenset({"kredensial", "pratama", "documents", "sdm", "sarpras", "aspek_lainnya", "export_pdf", "plkb",
                                "faskes"})
RUTE_BUAT = frozenset({"kredensial:baru", "plkb:baru"})


def fitur_aktif():
    return bool(getattr(settings, "RBAC_CABANG_AKTIF", False)) and bool(settings.AUTH_WAJIB)


@dataclass(frozen=True)
class Cakupan:
    peran: str
    wilayah_id: Optional[int] = None
    kantor_id: Optional[int] = None

    @property
    def nasional(self):
        return self.peran == "PUSAT"

    @property
    def boleh_membuat(self):
        return self.peran == "KC"

    def boleh_lihat(self, *, wilayah_id, kantor_id):
        if self.nasional:
            return True
        if self.peran == "KANWIL":
            return wilayah_id is not None and wilayah_id == self.wilayah_id
        return kantor_id is not None and kantor_id == self.kantor_id

    def boleh_tulis(self, *, kantor_id):
        return self.peran == "KC" and kantor_id is not None and kantor_id == self.kantor_id

    def saring_kredensial(self, qs):
        if self.nasional:
            return qs
        if self.peran == "KANWIL":
            return qs.filter(faskes__wilayah_id=self.wilayah_id)
        return qs.filter(faskes__kantor_id=self.kantor_id)

    def saring_plkb(self, qs):
        if self.nasional:
            return qs
        if self.peran == "KANWIL":
            return qs.filter(wilayah_id=self.wilayah_id)
        return qs.filter(kantor_id=self.kantor_id)

    def saring_kantor(self, qs):
        if self.nasional:
            return qs
        if self.peran == "KANWIL":
            return qs.filter(wilayah_id=self.wilayah_id)
        return qs.filter(pk=self.kantor_id)


def cakupan(user):
    """Cakupan pengguna ini, atau None bila tidak login / tanpa penugasan aktif. Di-cache per objek user (satu request)."""
    if user is None or not user.is_authenticated or not user.is_active:
        return None
    if hasattr(user, "_cakupan_plkk"):
        return user._cakupan_plkk
    from .models import PenugasanAkses

    p = PenugasanAkses.objects.filter(user=user, aktif=True).values("peran", "wilayah_id", "kantor_id").first()
    hasil = Cakupan(p["peran"], p["wilayah_id"], p["kantor_id"]) if p else None
    user._cakupan_plkk = hasil
    return hasil


def untuk_request(request):
    """Cakupan aktif untuk request (None bila fitur mati)."""
    return cakupan(getattr(request, "user", None)) if fitur_aktif() else None


def pastikan_boleh_tulis_kantor(request, kantor_id):
    """Dipanggil view pembuatan pengajuan: kantor yang dipilih harus kantor KC pengguna. Diam bila fitur mati."""
    if not fitur_aktif():
        return
    c = cakupan(request.user)
    if c is None or not c.boleh_tulis(kantor_id=kantor_id):
        raise PermissionDenied("Kantor Cabang di luar cakupan penugasan akun ini.")


def _lokasi_objek(route, kwargs):
    """(wilayah_id, kantor_id) pengajuan di URL, atau None bila tidak ada. Hanya untuk rute bersarang pengajuan."""
    if route.startswith("kredensial/<int:pk>/"):
        from apps.kredensial.models import Kredensial

        baris = Kredensial.objects.filter(pk=kwargs.get("pk")).values("faskes__wilayah_id", "faskes__kantor_id").first()
        return (baris["faskes__wilayah_id"], baris["faskes__kantor_id"]) if baris else None
    if route.startswith("plkb/<uuid:pk>/"):
        from apps.plkb.models import KredensialPLKB

        baris = KredensialPLKB.objects.filter(pk=kwargs.get("pk")).values("wilayah_id", "kantor_id").first()
        return (baris["wilayah_id"], baris["kantor_id"]) if baris else None
    return ()


class CakupanCabangMiddleware:
    """Penjaga RBAC Kanwil/KC pada setiap rute aplikasi. Diam bila fitur mati atau pengguna belum login (LoginDiperlukan)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not fitur_aktif():
            return None
        match = request.resolver_match
        if match is None or match.namespace not in NAMESPACE_APLIKASI:
            return None
        if not request.user.is_authenticated:
            return None  # LoginDiperlukanMiddleware sudah mengalihkan; jalur ini hanya bila konfigurasi tidak lazim
        c = cakupan(request.user)
        if c is None:
            return render(request, "403.html", {"pesan": "Akun Anda belum memiliki penugasan Kantor Cabang/Kanwil. "
                                                         "Hubungi administrator."}, status=403)
        nama = f"{match.namespace}:{match.url_name}"
        if nama in RUTE_BUAT and request.method not in METODE_AMAN and not c.boleh_membuat:
            raise PermissionDenied("Peran ini tidak dapat membuat pengajuan.")
        lokasi = _lokasi_objek(match.route, view_kwargs)
        if lokasi == ():
            return None  # bukan rute objek pengajuan (dashboard, baru, API): disaring di view/query
        if lokasi is None or not c.boleh_lihat(wilayah_id=lokasi[0], kantor_id=lokasi[1]):
            raise Http404("Pengajuan tidak ditemukan.")
        if request.method not in METODE_AMAN and not c.boleh_tulis(kantor_id=lokasi[1]):
            raise PermissionDenied("Pengajuan ini hanya dapat dibaca oleh peran Anda.")
        return None
