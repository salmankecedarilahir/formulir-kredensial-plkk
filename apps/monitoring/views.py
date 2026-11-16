"""Halaman masuk, keluar, dan dashboard monitoring nasional (read-only)."""

import logging

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import pembatas, queries
from .akses import halaman_monitoring, mulai_sesi, monitoring_wajib, punya_izin, sesi_kedaluwarsa
from .forms import FormFilter, FormMasuk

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


@halaman_monitoring
@monitoring_wajib
@require_safe
def dashboard(request):
    form = FormFilter(request.GET)
    form.is_valid()
    filter_ = form.nilai_valid()
    statistik, page, baris = queries.ambil(filter_, request.GET.get("halaman"))
    parameter = request.GET.copy()
    parameter.pop("halaman", None)
    konteks = {
        "form": form,
        "statistik": statistik,
        "page": page,
        "baris": baris,
        "ada_filter": any(filter_.__dict__.values()),
        "filter_tidak_valid": bool(form.errors),
        "query_tanpa_halaman": parameter.urlencode(),
        "waktu": timezone.localtime(),
    }
    return render(request, "monitoring/dashboard.html", konteks)
