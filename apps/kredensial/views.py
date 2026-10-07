from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.faskes.models import Faskes, ScopeRumahSakit, Wilayah

from . import services
from .forms import IdentitasPemilikForm, IdentitasPLKKForm, KredensialBaruForm
from .models import IdentitasPemilik, IdentitasPLKK, Kredensial, StatusKredensial
from .steps import susun_langkah

AKSI_DRAFT = "simpan_draft"
AKSI_LANJUT = "simpan_lanjut"


class DashboardView(TemplateView):
    template_name = "kredensial/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        jumlah_per_status = dict(
            Kredensial.objects.values_list("status").annotate(jumlah=Count("pk")).order_by()
        )
        context.update(
            jumlah_wilayah=Wilayah.objects.count(),
            jumlah_faskes=Faskes.objects.count(),
            jumlah_kredensial=sum(jumlah_per_status.values()),
            ringkasan_status=[
                (label, jumlah_per_status.get(value, 0)) for value, label in StatusKredensial.choices
            ],
            # Nama/kode yang ditampilkan berasal dari snapshot saat kredensial dibuat.
            kredensial_terbaru=Kredensial.objects.all()[:10],
        )
        return context


class KredensialBaruView(FormView):
    template_name = "kredensial/kredensial_baru.html"
    form_class = KredensialBaruForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        per_scope = dict(Faskes.objects.values_list("scope_rumah_sakit").annotate(n=Count("pk")).order_by())
        context.update(
            master_faskes_kosong=not per_scope,
            jumlah_belum_diverifikasi=per_scope.get(ScopeRumahSakit.BELUM_DIVERIFIKASI, 0),
            jumlah_bukan_rs=per_scope.get(ScopeRumahSakit.NON_RUMAH_SAKIT, 0),
        )
        return context

    def form_valid(self, form):
        try:
            kredensial = services.buat_kredensial(
                faskes=form.cleaned_data["faskes"],
                periode=form.cleaned_data["periode"],
                dibuat_oleh=self.request.user,
            )
        except services.KredensialError as exc:
            # Mis. dibuat bersamaan oleh admin lain, atau klasifikasi faskes berubah.
            form.kredensial_ada = getattr(exc, "kredensial", None)
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        messages.success(self.request, "Draft kredensial berhasil dibuat. Lengkapi Identitas PLKK.")
        return redirect("kredensial:identitas", pk=kredensial.pk)


def _ambil_kredensial(pk):
    return get_object_or_404(Kredensial.objects.select_related("faskes__wilayah", "dibuat_oleh"), pk=pk)


class KredensialDetailView(View):
    """Ringkasan kredensial: info faskes/periode/status, stepper, dan identitas tersimpan."""

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        context = {
            "kredensial": kredensial,
            "langkah": susun_langkah(kredensial),
            # Baris identitas seharusnya selalu ada; bila belum, tampilkan kosong tanpa menulis ke DB.
            "plkk": getattr(kredensial, "identitas_plkk", None) or IdentitasPLKK(kredensial=kredensial),
            "pemilik": getattr(kredensial, "identitas_pemilik", None) or IdentitasPemilik(kredensial=kredensial),
        }
        return render(request, "kredensial/kredensial_detail.html", context)


class IdentitasView(View):
    """Isi Identitas PLKK dan Identitas Pemilik.

    Dua tombol submit:
      - "Simpan Draft"        : menyimpan tanpa mewajibkan isian; tetap di halaman ini.
      - "Simpan & Lanjutkan"  : mewajibkan isian wajib; bila lolos, status DRAFT -> IN_PROGRESS
                                lalu kembali ke detail (tahap Legalitas belum tersedia).
    Nama dan kode faskes tidak dapat diubah dari sini: keduanya dari snapshot kredensial.
    """

    template_name = "kredensial/identitas.html"

    def _forms(self, kredensial, data=None, lengkap=False):
        plkk, _ = IdentitasPLKK.objects.get_or_create(kredensial=kredensial)
        pemilik, _ = IdentitasPemilik.objects.get_or_create(kredensial=kredensial)
        return (
            IdentitasPLKKForm(data, instance=plkk, prefix="plkk", lengkap=lengkap),
            IdentitasPemilikForm(data, instance=pemilik, prefix="pemilik", lengkap=lengkap),
        )

    def _tolak_bila_terkunci(self, request, kredensial):
        if kredensial.identitas_bisa_diedit:
            return None
        messages.warning(
            request,
            f"Kredensial berstatus {kredensial.get_status_display()}; identitas tidak dapat diubah.",
        )
        return redirect("kredensial:detail", pk=kredensial.pk)

    def _render(self, request, kredensial, form_plkk, form_pemilik, status=200):
        context = {
            "kredensial": kredensial,
            "langkah": susun_langkah(kredensial, aktif="identitas"),
            "form_plkk": form_plkk,
            "form_pemilik": form_pemilik,
            "AKSI_DRAFT": AKSI_DRAFT,
            "AKSI_LANJUT": AKSI_LANJUT,
        }
        return render(request, self.template_name, context, status=status)

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = self._tolak_bila_terkunci(request, kredensial)
        if terkunci:
            return terkunci
        return self._render(request, kredensial, *self._forms(kredensial))

    def post(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = self._tolak_bila_terkunci(request, kredensial)
        if terkunci:
            return terkunci

        lanjut = request.POST.get("aksi") == AKSI_LANJUT
        form_plkk, form_pemilik = self._forms(kredensial, data=request.POST, lengkap=lanjut)
        if not (form_plkk.is_valid() and form_pemilik.is_valid()):
            messages.error(
                request,
                "Identitas belum disimpan. Lengkapi isian yang wajib dan periksa kolom yang bertanda salah."
                if lanjut
                else "Draft belum disimpan. Periksa kolom yang bertanda salah.",
            )
            return self._render(request, kredensial, form_plkk, form_pemilik, status=200)

        with transaction.atomic():
            form_plkk.save()
            form_pemilik.save()
            if lanjut:
                services.tandai_identitas_selesai(kredensial)

        if lanjut:
            messages.success(request, "Identitas berhasil disimpan. Tahap Legalitas belum tersedia.")
            return redirect("kredensial:detail", pk=kredensial.pk)
        messages.success(request, "Draft identitas berhasil disimpan.")
        return redirect("kredensial:identitas", pk=kredensial.pk)
