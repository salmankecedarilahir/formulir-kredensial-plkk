from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
import re
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from apps.accounts.aktor import aktor_untuk
from apps.documents.forms import UploadDokumenForm
from apps.documents.models import Dokumen, JenisDokumen
from apps.documents.services import PESAN_OCR_GAGAL
from apps.export_pdf import services as export_services
from apps.export_pdf.form_layout import tanggal_panjang
from apps.faskes import klasifikasi
from apps.kredensial.models import Kredensial
from apps.kredensial.views import _panel_bukti, _panel_dokumen, _panel_sip_rekap
from apps.sdm import rekap
from apps.sdm.views import REKAP_DIKONFIRMASI, konteks_rekap, simpan_rekap, upload_rekap
from . import dokumen, katalog, pdf, services
from .forms import ID_FORM, FormulirPratamaForm
from .scoring import hitung

TEKS_KONFIRMASI_REKAP = "Konfirmasi rekap & isi butir dokter"


def ambil(pk):
    return get_object_or_404(Kredensial.objects.select_related("faskes", "pratama"),
                             pk=pk, jenis_formulir="PRATAMA")


def _legalitas(request, kredensial, form):
    """Butir legalitas + dokumen pendukung: [(nomor, field, ekstra)]; ekstra kosong untuk butir tanpa dokumen."""
    dok = dokumen.dokumen_current(kredensial)
    masalah = dokumen.masalah_tersimpan(kredensial.pratama, form.evaluasi)
    histori = list(Dokumen.objects.filter(kredensial=kredensial, is_current=False,
                                          jenis__in=dokumen.JENIS_DOKUMEN_BUTIR.values())
                   .select_related("diupload_oleh").order_by("-diganti_pada", "-pk"))
    baca_otomatis = request.GET.get("baca")

    def ya(kode):
        nilai = form.data.get(kode) if form.is_bound else kredensial.pratama.jawaban.get(kode)
        return nilai == dokumen.YA

    ekstra = {}
    for kode, jenis in dokumen.JENIS_DOKUMEN_BUTIR.items():
        sip = jenis == JenisDokumen.SIP
        slug, prefix = ("sip", "sip") if sip else ("izin-operasional", "izin")
        ekstra[kode] = dict(
            jenis_dokumen=jenis, mode_rekap=sip,
            panel=[_panel_sip_rekap(d, {}, baca_otomatis) if sip else _panel_dokumen(d, {}, {}) for d in dok[jenis]],
            histori=[h for h in histori if h.jenis == jenis],
            form_upload=UploadDokumenForm(prefix=prefix),
            url_upload=reverse("documents:upload", args=[kredensial.pk, slug]),
            rekap=rekap.evaluasi_legalitas(kredensial) if sip else None,
        )
    for kode, jenis in dokumen.JENIS_BUKTI_BUTIR.items():
        ekstra[kode] = dict(bukti=_panel_bukti(kredensial, jenis, dok[jenis], tampil=ya(kode)))
    for kode in ekstra:
        ekstra[kode].update(evaluasi=form.evaluasi.get(kode), masalah=masalah.get(kode) if ya(kode) else None)
    _, _, kelompok, _ = next(b for b in form.bagian if b[3] == "legalitas")
    return [(nomor, field, ekstra.get(field.name, {})) for _, baris in kelompok for nomor, field in baris]


class FormulirView(View):
    def dispatch(self, request, pk, **kwargs):
        self.kredensial = ambil(pk)
        if not services.boleh_edit(self.kredensial):
            raise Http404("Pengisian Pratama tidak aktif atau klasifikasi berubah. Buka hasil historis dari dashboard.")
        return super().dispatch(request, pk, **kwargs)

    def halaman(self, request, form, *, form_rekap=None, form_upload_rekap=None):
        k = self.kredensial
        legalitas = _legalitas(request, k, form)
        return render(request, "pratama/formulir.html", dict(kredensial=k, form=form,
            jenis=services.label_jenis(k),
            dasar_nama=k.dasar_formulir == klasifikasi.DASAR_NAMA,
            jenis_di_luar_pilihan=k.jenis_faskes_snapshot not in katalog.JENIS,
            legalitas=legalitas, bukti=[e["bukti"] for _, _, e in legalitas if e.get("bukti")],
            bisa_diedit=True, ID_FORM=ID_FORM, maks_byte=settings.DOKUMEN_UKURAN_MAKS_BYTE, PESAN_OCR_GAGAL=PESAN_OCR_GAGAL,
            teks_konfirmasi=TEKS_KONFIRMASI_REKAP,
            rekap_dikonfirmasi_pada=k.pratama.rekap_dikonfirmasi_pada,
            **konteks_rekap(request, k, dikonfirmasi_pada=k.pratama.rekap_dikonfirmasi_pada, form_rekap=form_rekap,
                            form_upload=form_upload_rekap)))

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
        if request.POST.get("otomatis") == "1":  # simpan otomatis sebelum upload/konfirmasi dokumen: tanpa pesan
            return redirect("pratama:formulir", pk=pk)
        messages.success(request, "Isian Pratama tersimpan.")
        return redirect("pratama:hasil", pk=pk)


class _AksiRekapView(FormulirView):
    """Tabel Rekap SIP Dokter Formulir Pratama (sama dengan Aspek SDM RS)."""
    http_method_names = ["post"]

    def kembali(self):
        return redirect(f"{reverse('pratama:formulir', args=[self.kredensial.pk])}#rekap-sip")

    def halaman_rekap(self, request, **kwargs):
        record = self.kredensial.pratama
        return self.halaman(request, FormulirPratamaForm(kredensial=self.kredensial,
            initial={**record.identitas, **record.jawaban, "revisi": record.revisi}), **kwargs)


class SimpanRekapView(_AksiRekapView):
    def post(self, request, pk):
        hasil = simpan_rekap(request, self.kredensial,
                             render_halaman=lambda form_rekap: self.halaman_rekap(request, form_rekap=form_rekap))
        if hasil == REKAP_DIKONFIRMASI:
            messages.success(request, "Rekap SIP Dokter dikonfirmasi. Butir Dokter umum dan Dokter spesialis terisi dari "
                             "rekap; periksa lalu tekan Simpan.")
            return redirect(f"{reverse('pratama:formulir', args=[pk])}#sdm")
        return hasil or self.kembali()


class UploadRekapView(_AksiRekapView):
    def post(self, request, pk):
        return upload_rekap(request, self.kredensial, kembali=self.kembali,
                            render_halaman=lambda form: self.halaman_rekap(request, form_upload_rekap=form),
                            teks_konfirmasi=TEKS_KONFIRMASI_REKAP)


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
            identitas=[(i["label"], tanggal_panjang(record.identitas.get(i["kode"], "")) if i.get("tipe") == "date"
                        else record.identitas.get(i["kode"], "")) for i in (*katalog.IDENTITAS, *katalog.PENGESAHAN)],
            dokumen=Dokumen.objects.filter(kredensial=k, is_current=True).order_by("diupload_pada", "pk"),
            bisa_edit=services.boleh_edit(k), klasifikasi_berubah=not services.klasifikasi_konsisten(k),
            dasar_nama=k.dasar_formulir == klasifikasi.DASAR_NAMA,
            arsip=export_services.konteks_arsip_pratama(k),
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
            messages.error(request, f"PDF belum dapat dibuat. {exc}")
            return redirect("pratama:hasil", pk=pk)
        kode = re.sub(r"[^A-Za-z0-9._-]+", "-", k.kode_faskes_snapshot).strip("-") or "faskes"
        response = HttpResponse(isi, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="kredensialing-pratama-{kode}-{k.periode}.pdf"'
        response["Cache-Control"] = "no-store, private"
        response["X-Content-Type-Options"] = "nosniff"
        return response
