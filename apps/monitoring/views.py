"""Halaman masuk, keluar, dashboard monitoring nasional, dan rincian per Kanwil / Kantor Cabang (read-only)."""

import logging
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import draft, ekspor_views, pembatas, queries
from . import kanwil as kanwil_
from .akses import halaman_monitoring, mulai_sesi, monitoring_wajib, punya_izin, sesi_kedaluwarsa
from .forms import FormFilter, FormFilterRincian, FormKonfirmasiDraft, FormMasuk, urut_valid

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


def _tanpa(get, *kunci):
    """Query string GET saat ini tanpa parameter `kunci` (untuk tautan urutan/halaman)."""
    salinan = get.copy()
    for k in kunci:
        salinan.pop(k, None)
    return salinan.urlencode()


def _query_rincian(filter_):
    """Query string filter yang dibawa ke halaman Kanwil/cabang: hanya nilai yang SUDAH lolos validasi, tanpa Wilayah/Kantor."""
    data = {"q": filter_.q, "jenis": filter_.jenis, "periode": filter_.periode or "", "status": filter_.status}
    return urlencode({k: v for k, v in data.items() if v})


@halaman_monitoring
@monitoring_wajib
@require_safe
def dashboard(request):
    form = FormFilter(request.GET)
    form.is_valid()
    filter_ = form.nilai_valid()
    tab_dihapus = request.GET.get("tab") == TAB_DIHAPUS
    statistik, page, baris = queries.ambil(filter_, request.GET.get("halaman"), tab_dihapus=tab_dihapus)
    urut = urut_valid(request.GET.get("urut"))
    rekap = kanwil_.rekap_nasional(filter_, urut, total_nasional=kanwil_.ringkas(statistik, statistik["draft_dihapus"]))
    parameter = request.GET.copy()
    parameter.pop("halaman", None)
    filter_saja = parameter.copy()
    filter_saja.pop("tab", None)
    filter_saja.pop("urut", None)
    konteks = {
        "rekap": rekap,
        "query_rincian": _query_rincian(filter_),
        "query_tanpa_urut": _tanpa(request.GET, "urut", "halaman"),
        "form": form,
        "statistik": statistik,
        "page": page,
        "baris": baris,
        "tab_dihapus": tab_dihapus,
        "boleh_kelola": draft.boleh_kelola(request.user),
        "boleh_ekspor": ekspor_views.boleh_ekspor(request.user),
        "ada_filter": any(filter_.__dict__.values()),
        "filter_tidak_valid": bool(form.errors),
        "query_tanpa_halaman": parameter.urlencode(),
        "query_filter": filter_saja.urlencode(),
        "waktu": timezone.localtime(),
    }
    return render(request, "monitoring/dashboard.html", konteks)


def _form_rincian(request):
    form = FormFilterRincian(request.GET)
    form.is_valid()
    return form, form.nilai_valid()


@halaman_monitoring
@monitoring_wajib
@require_safe
def kanwil(request, wilayah_id):
    """Rincian satu Kanwil: jumlah pengajuan per Kantor Cabang (hanya-baca)."""
    wilayah = kanwil_.wilayah_atau_none(wilayah_id)
    if wilayah is None:
        raise Http404("Kanwil tidak ditemukan.")
    form, filter_ = _form_rincian(request)
    urut = urut_valid(request.GET.get("urut"))
    konteks = {
        "wilayah": wilayah,
        "rekap": kanwil_.rekap_kanwil(wilayah, filter_, urut),
        "query_tanpa_urut": _tanpa(request.GET, "urut"),
        "form": form,
        "ada_filter": any(filter_.__dict__.values()),
        "filter_tidak_valid": bool(form.errors),
        "query_rincian": _query_rincian(filter_),
        "waktu": timezone.localtime(),
    }
    return render(request, "monitoring/kanwil.html", konteks)


@halaman_monitoring
@monitoring_wajib
@require_safe
def cabang(request, wilayah_id, kantor_id=None):
    """Daftar pengajuan satu Kantor Cabang (atau yang belum terpetakan ke cabang) dalam satu Kanwil, 50 baris per halaman."""
    wilayah = kanwil_.wilayah_atau_none(wilayah_id)
    if wilayah is None:
        raise Http404("Kanwil tidak ditemukan.")
    kantor = None
    if kantor_id is not None:
        kantor = kanwil_.kantor_atau_none(wilayah, kantor_id)
        if kantor is None:  # cabang tidak ada atau milik Kanwil lain
            raise Http404("Kantor cabang tidak ditemukan pada Kanwil ini.")
    form, filter_ = _form_rincian(request)
    total, page, baris = kanwil_.daftar_cabang(wilayah, kantor, filter_, request.GET.get("halaman"))
    konteks = {
        "wilayah": wilayah,
        "kantor": kantor,
        "nama_cabang": kantor.nama if kantor else kanwil_.LABEL_BELUM_TERPETAKAN,
        "total": total,
        "page": page,
        "baris": baris,
        "form": form,
        "ada_filter": any(filter_.__dict__.values()),
        "filter_tidak_valid": bool(form.errors),
        "query_tanpa_halaman": _tanpa(request.GET, "halaman"),
        "query_rincian": _query_rincian(filter_),
        "waktu": timezone.localtime(),
    }
    return render(request, "monitoring/cabang.html", konteks)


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
