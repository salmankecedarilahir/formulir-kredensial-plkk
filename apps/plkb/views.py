from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.decorators.http import require_GET

from apps.faskes.models import KantorCabang, Wilayah
from . import katalog, services
from .forms import BuatPLKBForm, FormulirPLKBForm


class AktifMixin:
    def dispatch(self, request, *args, **kwargs):
        if not services.aktif():
            raise Http404("Pengisian PLKB tidak aktif.")
        return super().dispatch(request, *args, **kwargs)


class BuatView(AktifMixin, View):
    def get(self, request):
        initial = {k: request.GET.get(k, "") for k in ("wilayah", "kantor", "nama")}
        return render(request, "plkb/baru.html", {"form": BuatPLKBForm(initial=initial)})

    def post(self, request):
        form = BuatPLKBForm(request.POST)
        if form.is_valid():
            try:
                record = services.buat(data=form.cleaned_data, request=request)
            except services.DuplikatPLKB:
                # Same response for owners and other browsers: no ID, identity, answers or private link.
                form.add_error(None, "Draft PLKB dengan nama, Kantor Cabang, dan periode tersebut sudah tersedia. Periksa Kredensial Saya.")
            except (KantorCabang.DoesNotExist, ValidationError):
                form.add_error(None, "Kanwil atau Kantor Cabang telah berubah. Muat ulang dan periksa kembali pilihan.")
            else:
                return redirect("plkb:formulir", pk=record.pk)
        return render(request, "plkb/baru.html", {"form": form})


@require_GET
def api_kantor(request):
    if not services.aktif():
        raise Http404("Pengisian PLKB tidak aktif.")
    try:
        pk = int(request.GET.get("wilayah", ""))
        if not 0 < pk < 2**63:
            raise ValueError
    except ValueError:
        return JsonResponse({"error": "Parameter wilayah harus berupa ID wilayah yang valid."}, status=400)
    qs = KantorCabang.objects.filter(wilayah_id=pk, wilayah__in=Wilayah.objects.pilihan()).order_by("nama")
    return JsonResponse({"results": list(qs.values("id", "nama"))})


class MilikMixin:
    def dispatch(self, request, pk, **kwargs):
        self.record = get_object_or_404(services.terlihat(request), pk=pk)
        if self.record.versi_katalog != katalog.VERSI:
            raise Http404("Versi katalog berbeda; hasil tidak dinilai ulang otomatis.")
        return super().dispatch(request, pk, **kwargs)


class DetailView(MilikMixin, View):
    def get(self, request, pk):
        return redirect("plkb:hasil", pk=pk)


class FormulirView(MilikMixin, AktifMixin, View):
    def get(self, request, pk):
        form = FormulirPLKBForm(record=self.record,
            initial={**self.record.identitas, **self.record.jawaban, "revisi": self.record.revisi})
        return render(request, "plkb/formulir.html", {"form": form, "record": self.record})

    def post(self, request, pk):
        action = request.POST.get("aksi")
        if action not in {"draft", "selesai", "simpan"}:
            raise Http404("Aksi tidak dikenal.")
        try:
            record, form, saved, stale = services.simpan(
                pk=pk, data=request.POST, request=request, lengkap=action in {"selesai", "simpan"})
            if action == "simpan" and not saved and not stale:
                # Satu tombol "Simpan": belum lengkap -> disimpan sebagai draft, butir yang kurang tetap ditandai.
                record, draft, saved_draft, stale = services.simpan(pk=pk, data=request.POST, request=request, lengkap=False)
                if not saved_draft:
                    return render(request, "plkb/formulir.html", {"form": draft, "record": record},
                                  status=409 if stale else 200)
                data = request.POST.copy()
                data["revisi"] = str(record.revisi)
                form = FormulirPLKBForm(data, record=record, lengkap=True)
                form.is_valid()
                messages.warning(request, "Isian PLKB tersimpan, tetapi belum lengkap. Lengkapi butir yang bertanda merah.")
                return render(request, "plkb/formulir.html", {"form": form, "record": record})
        except ValidationError:
            raise Http404("Data tidak sesuai katalog PLKB.") from None
        if not saved:
            return render(request, "plkb/formulir.html", {"form": form, "record": record}, status=409 if stale else 200)
        messages.success(request, "Isian PLKB tersimpan.")
        return redirect("plkb:hasil", pk=pk)


class HasilView(MilikMixin, View):
    def get(self, request, pk):
        try:
            context = services.hasil(self.record)
        except ValidationError:
            raise Http404("Isian tidak sesuai katalog PLKB.") from None
        return render(request, "plkb/hasil.html", context)


class PdfView(MilikMixin, View):
    http_method_names = ["get"]

    def get(self, request, pk):
        from .pdf import PdfBelumLengkap, bangun_pdf
        try:
            content = bangun_pdf(self.record)
        except PdfBelumLengkap:
            messages.error(request, "PDF belum tersedia. Lengkapi formulir lalu pilih Simpan isian lengkap.")
            return redirect("plkb:hasil", pk=pk)
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="kredensial-plkb-{self.record.periode}.pdf"'
        response["Cache-Control"] = "no-store, private"
        response["X-Content-Type-Options"] = "nosniff"
        return response
