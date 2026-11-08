from django.contrib import messages
from django.core.exceptions import ValidationError
import re
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from apps.accounts.aktor import aktor_untuk
from apps.faskes import klasifikasi
from apps.kredensial.models import Kredensial
from . import katalog, pdf, services
from .forms import FormulirPratamaForm
from .scoring import hitung


def ambil(pk):
    return get_object_or_404(Kredensial.objects.select_related("faskes", "pratama"),
                             pk=pk, jenis_formulir="PRATAMA")


class FormulirView(View):
    def dispatch(self, request, pk, **kwargs):
        self.kredensial = ambil(pk)
        if not services.boleh_edit(self.kredensial):
            raise Http404("Pengisian Pratama tidak aktif atau klasifikasi berubah. Buka hasil historis dari dashboard.")
        return super().dispatch(request, pk, **kwargs)

    def halaman(self, request, form):
        return render(request, "pratama/formulir.html", dict(kredensial=self.kredensial, form=form,
            jenis=services.label_jenis(self.kredensial),
            dasar_nama=self.kredensial.dasar_formulir == klasifikasi.DASAR_NAMA,
            jenis_di_luar_pilihan=self.kredensial.jenis_faskes_snapshot not in katalog.JENIS))

    def get(self, request, pk):
        record = self.kredensial.pratama
        if record.versi_katalog != katalog.VERSI:
            raise Http404("Versi katalog berbeda.")
        return self.halaman(request, FormulirPratamaForm(kredensial=self.kredensial,
            initial={**record.identitas, **record.jawaban, "revisi": record.revisi}))

    def post(self, request, pk):
        aksi = request.POST.get("aksi")
        if aksi not in {"draft", "selesai", "simpan"}:
            raise Http404("Aksi tidak dikenal.")
        try:
            form, saved = services.simpan(pk=pk, data=request.POST,
                lengkap=aksi in {"selesai", "simpan"}, user=aktor_untuk(request))
            if aksi == "simpan" and not saved and request.POST.get("revisi") == str(self.kredensial.pratama.revisi):
                # Satu tombol "Simpan": belum lengkap -> disimpan sebagai draft, butir yang kurang tetap ditandai.
                draft, saved_draft = services.simpan(pk=pk, data=request.POST, lengkap=False, user=aktor_untuk(request))
                if not saved_draft:
                    return self.halaman(request, draft)
                data = request.POST.copy()
                data["revisi"] = str(type(self.kredensial.pratama).objects.get(kredensial_id=pk).revisi)
                form = FormulirPratamaForm(data, kredensial=self.kredensial, lengkap=True)
                form.is_valid()
                messages.warning(request, "Isian Pratama tersimpan, tetapi belum lengkap. Lengkapi butir yang bertanda merah.")
                return self.halaman(request, form)
        except ValidationError:
            raise Http404("Data tidak sesuai katalog; penyimpanan ditolak.") from None
        if not saved:
            return self.halaman(request, form)
        messages.success(request, "Isian Pratama tersimpan.")
        return redirect("pratama:hasil", pk=pk)


class HasilView(View):
    def get(self, request, pk):
        k = ambil(pk)
        record = k.pratama
        if record.versi_katalog != katalog.VERSI:
            raise Http404("Versi katalog berbeda; hasil tidak dinilai ulang otomatis.")
        bagian = []
        for title, items in [("A. Aspek Legalitas", katalog.LEGALITAS), *[(a["label"], a["items"]) for a in katalog.ASPEK]]:
            rows = []
            for i in items:
                p = next((p for p in i["pilihan"] if p["kode"] == record.jawaban.get(i["kode"])), None)
                rows.append(dict(label=i["label"], jawaban=katalog.label_pilihan(p) if p else "Belum dijawab", skor=p.get("skor") if p else None))
            bagian.append((title, rows))
        return render(request, "pratama/hasil.html", dict(kredensial=k, record=record,
            jenis=services.label_jenis(k) if services.jenis_sah(k) else None, hasil=hitung(record.jawaban), bagian=bagian,
            identitas=[(i["label"], record.identitas.get(i["kode"], "")) for i in (*katalog.IDENTITAS, *katalog.PENGESAHAN)],
            bisa_edit=services.boleh_edit(k), klasifikasi_berubah=not services.klasifikasi_konsisten(k),
            dasar_nama=k.dasar_formulir == klasifikasi.DASAR_NAMA,
            workbook_sha256=katalog.SUMBER["workbook_sha256"]))


class PdfView(View):
    """PDF hasil dari data tersimpan. Hanya isian lengkap; baca-saja (tidak mengubah data maupun status)."""
    http_method_names = ["get"]

    def get(self, request, pk):
        k = ambil(pk)
        record = k.pratama
        if record.versi_katalog != katalog.VERSI:
            raise Http404("Versi katalog berbeda; hasil tidak dinilai ulang otomatis.")
        try:
            isi = pdf.bangun_pdf(k)
        except pdf.PdfTidakBisaDibuat as exc:
            messages.error(request, f"PDF belum dapat dibuat. {exc} Lengkapi isian lalu pilih “Simpan isian lengkap”.")
            return redirect("pratama:hasil", pk=pk)
        kode = re.sub(r"[^A-Za-z0-9._-]+", "-", k.kode_faskes_snapshot).strip("-") or "faskes"
        response = HttpResponse(isi, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="kredensialing-pratama-{kode}-{k.periode}.pdf"'
        response["Cache-Control"] = "no-store, private"
        response["X-Content-Type-Options"] = "nosniff"
        return response
