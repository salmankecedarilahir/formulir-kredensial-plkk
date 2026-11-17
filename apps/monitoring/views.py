"""Halaman masuk, keluar, dan dashboard monitoring nasional (read-only)."""

import logging
from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import draft, pembatas, queries
from .akses import halaman_monitoring, mulai_sesi, monitoring_wajib, punya_izin, sesi_kedaluwarsa
from .forms import FormFilter, FormKonfirmasiDraft, FormMasuk

logger = logging.getLogger(__name__)

# Satu pesan untuk semua kegagalan: username tidak ada, sandi salah, akun nonaktif, atau akun tanpa izin monitoring.
PESAN_GAGAL_MASUK = "Username atau password salah."


@sensitive_post_parameters("password")
@halaman_monitoring
@require_http_methods(["GET", "HEAD", "POST"])
def masuk(request):
    if punya_izin(request.user) and not sesi_kedaluwarsa(request):
        return redirect("monitoring:dashboard")
    if request.method != "POST":
        return render(request, "monitoring/masuk.html", {"form": FormMasuk()})

    hasil = pembatas.catat_percobaan(request)
    if not hasil.diizinkan:
        return render(request, "monitoring/masuk.html", {"form": FormMasuk(), "pesan_tolak": hasil.pesan}, status=hasil.status)

    form = FormMasuk(request.POST)
    if form.is_valid():
        user = authenticate(request, username=form.cleaned_data["username"], password=form.cleaned_data["password"])
        if user is not None and punya_izin(user):
            login(request, user)  # memutar kunci sesi (cegah session fixation)
            mulai_sesi(request)
            pembatas.hapus_percobaan(hasil.percobaan_pk)
            logger.info("Login monitoring berhasil (akun %s, klien %s).", user.pk, hasil.jejak)
            return redirect("monitoring:dashboard")
    # Sengaja tidak mencatat username/sandi yang diketik (bisa saja sandi yang salah masuk kolom username).
    logger.warning("Login monitoring gagal (klien %s).", hasil.jejak)
    return render(request, "monitoring/masuk.html", {"form": FormMasuk(), "pesan_tolak": PESAN_GAGAL_MASUK})


@halaman_monitoring
@require_POST
def keluar(request):
    logout(request)  # menghapus sesi di server (flush), bukan sekadar cookie
    messages.success(request, "Anda sudah keluar.")
    return redirect("monitoring:masuk")


TAB_DIHAPUS = "dihapus"


@halaman_monitoring
@monitoring_wajib
@require_safe
def dashboard(request):
    form = FormFilter(request.GET)
    form.is_valid()
    filter_ = form.nilai_valid()
    tab_dihapus = request.GET.get("tab") == TAB_DIHAPUS
    statistik, page, baris = queries.ambil(filter_, request.GET.get("halaman"), tab_dihapus=tab_dihapus)
    parameter = request.GET.copy()
    parameter.pop("halaman", None)
    filter_saja = parameter.copy()
    filter_saja.pop("tab", None)
    konteks = {
        "form": form,
        "statistik": statistik,
        "page": page,
        "baris": baris,
        "tab_dihapus": tab_dihapus,
        "boleh_kelola": draft.boleh_kelola(request.user),
        "ada_filter": any(filter_.__dict__.values()),
        "filter_tidak_valid": bool(form.errors),
        "query_tanpa_halaman": parameter.urlencode(),
        "query_filter": filter_saja.urlencode(),
        "waktu": timezone.localtime(),
    }
    return render(request, "monitoring/dashboard.html", konteks)


def kelola_draft_wajib(view):
    """Setelah monitoring_wajib: akun juga wajib punya izin eksplisit `monitoring.kelola_draft`, selain itu 403 tanpa data."""

    @wraps(view)
    def dibungkus(request, *args, **kwargs):
        if not draft.boleh_kelola(request.user):
            logger.warning("Aksi draft monitoring ditolak: akun %s tanpa izin kelola_draft.", request.user.pk)
            return render(request, "monitoring/tanpa_izin.html", status=403)
        return view(request, *args, **kwargs)

    return dibungkus


def _kembali_ke_dashboard(tab_dihapus=False):
    url = reverse("monitoring:dashboard")
    return redirect(f"{url}?tab={TAB_DIHAPUS}" if tab_dihapus else url)


def _aksi_draft(request, sumber, objek_id, *, aksi):
    """GET/HEAD = halaman konfirmasi (hanya-baca). POST = jalankan aksi setelah konfirmasi dicentang."""
    if sumber not in draft.SUMBER_SAH:
        raise Http404("Pengajuan tidak ditemukan.")
    objek = draft.ambil(sumber, objek_id)
    data = draft.ringkasan(objek)
    penanda = draft.penanda(objek)
    form = FormKonfirmasiDraft(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            if aksi == "hapus":
                draft.hapus(request, sumber, objek_id, form.cleaned_data["alasan"])
                messages.success(request, f"Draft {data['nama']} ({data['id_tampil']}, pengajuan ke-{data['nomor']}) dihapus dari daftar aktif. "
                                          "Data dan lampiran tetap tersimpan; dapat dipulihkan dari tab Draft Dihapus.")
                return _kembali_ke_dashboard()
            draft.pulihkan(request, sumber, objek_id)
            messages.success(request, f"Draft {data['nama']} ({data['id_tampil']}) dipulihkan ke daftar aktif.")
            return _kembali_ke_dashboard(tab_dihapus=True)
        except draft.AksiDitolak as exc:
            messages.error(request, exc.pesan)
            return _kembali_ke_dashboard(tab_dihapus=aksi == "pulihkan")
    status = 200
    if request.method == "POST":
        status = 400
    konteks = {"aksi": aksi, "data": data, "penanda": penanda, "form": form,
               "dapat_dijalankan": (penanda is None and data["status"] == draft.StatusKredensial.DRAFT) if aksi == "hapus" else penanda is not None}
    return render(request, "monitoring/konfirmasi_draft.html", konteks, status=status)


@halaman_monitoring
@monitoring_wajib
@kelola_draft_wajib
@require_http_methods(["GET", "HEAD", "POST"])
def hapus_draft(request, sumber, objek_id):
    return _aksi_draft(request, sumber, objek_id, aksi="hapus")


@halaman_monitoring
@monitoring_wajib
@kelola_draft_wajib
@require_http_methods(["GET", "HEAD", "POST"])
def pulihkan_draft(request, sumber, objek_id):
    return _aksi_draft(request, sumber, objek_id, aksi="pulihkan")
