"""Dokumen akhir (Tahap 8). Semua URL bersarang di bawah kredensial:

    /kredensial/<pk>/dokumen-akhir/generate/                          POST  buat export PDF resmi versi berikutnya
    /kredensial/<pk>/dokumen-akhir/v<versi>/unduh/                    GET   PDF hasil export (belum bertanda tangan)
    /kredensial/<pk>/dokumen-akhir/v<versi>/bertanda-tangan/upload/   POST  upload PDF bertanda tangan untuk versi itu
    /kredensial/<pk>/dokumen-akhir/v<versi>/bertanda-tangan/r<n>/unduh/  GET  PDF bertanda tangan revisi n

Kepemilikan selalu dari URL: export dicari dengan kredensial DAN versi; PDF bertanda tangan dengan export
DAN revisi, sehingga versi/revisi milik kredensial lain menghasilkan 404. Body POST tidak pernah dibaca
untuk nilai, versi, atau kredensial (hanya file upload dan tujuan kembali). Tanpa autentikasi pengguna (aplikasi demo).
Berlaku untuk formulir RS dan Pratama; Generate/upload Pratama hanya selama Formulir Pratama aktif (selain itu 404).
"""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views import View

from apps.accounts.aktor import aktor_untuk
from apps.documents.views import respons_storage_gagal
from apps.faskes import klasifikasi
from apps.kredensial.views import _ambil_kredensial
from apps.pratama import services as pratama_services

from . import services
from .forms import UploadPDFBertandaTanganForm
from .models import ExportPDF, PDFBertandaTangan

ANCHOR = "#dokumen-akhir"
TUJUAN_KEMBALI = {"review": "kredensial:review", "detail": "kredensial:detail"}


def _pratama(kredensial):
    return kredensial.jenis_formulir == klasifikasi.FORMULIR_PRATAMA


def _ambil(pk, *, ubah=False):
    """Kredensial RS atau Pratama. Aksi yang mengubah data (Generate/upload) untuk Pratama hanya saat formulirnya aktif."""
    kredensial = _ambil_kredensial(pk, semua_formulir=True)
    if ubah and _pratama(kredensial) and not pratama_services.aktif():
        raise Http404("Formulir Pratama tidak aktif.")
    return kredensial


def _kembali(request, kredensial):
    if _pratama(kredensial):  # dokumen akhir Pratama ada di halaman Hasil Pratama
        return redirect(reverse("pratama:hasil", args=[kredensial.pk]) + ANCHOR)
    tujuan = TUJUAN_KEMBALI.get(request.POST.get("kembali"), "kredensial:review")
    return redirect(reverse(tujuan, args=[kredensial.pk]) + ANCHOR)


def _ambil_export(kredensial, versi):
    return get_object_or_404(ExportPDF.objects.select_related("kredensial"), kredensial=kredensial, versi=versi)


def _sajikan(berkas_field, nama_file):
    try:
        berkas = berkas_field.open("rb")
    except (FileNotFoundError, ValueError) as exc:
        raise Http404("File tidak ditemukan di storage.") from exc
    except OSError as exc:  # storage/SDK gagal (bukan "tidak ada"): jangan jadi HTTP 500 mentah
        return respons_storage_gagal(exc)
    response = FileResponse(berkas, content_type="application/pdf", as_attachment=False, filename=nama_file)
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class GenerateExportView(View):
    """Buat export PDF resmi. Tidak ada nilai yang dibaca dari POST: Review dihitung ulang di server."""

    http_method_names = ["post"]

    def post(self, request, pk):
        kredensial = _ambil(pk, ubah=True)
        try:
            export = services.buat_export(kredensial, oleh=aktor_untuk(request))
        except services.ExportDitolak as exc:
            messages.error(request, f"{exc} Alasan: " + " ".join(exc.alasan))
            return _kembali(request, kredensial)
        except services.KredensialSudahDihapus as exc:  # halaman kredensial sudah tidak ada: kembali ke dashboard
            messages.warning(request, str(exc))
            return redirect("kredensial:dashboard")
        except services.ExportError as exc:
            messages.error(request, str(exc))
            return _kembali(request, kredensial)
        messages.success(
            request,
            f"PDF resmi export v{export.versi} berhasil dibuat. Unduh dan cetak, tandatangani secara manual, "
            "lalu upload hasil scan-nya.",
        )
        for p in export.peringatan:
            messages.warning(request, f"Export v{export.versi}: {p}")
        return _kembali(request, kredensial)


class UnduhExportView(View):
    http_method_names = ["get"]

    def get(self, request, pk, versi):
        export = _ambil_export(_ambil(pk), versi)
        return _sajikan(export.file, export.nama_file)


class UploadPDFBertandaTanganView(View):
    http_method_names = ["post"]

    def post(self, request, pk, versi):
        kredensial = _ambil(pk, ubah=True)
        export = _ambil_export(kredensial, versi)
        form = UploadPDFBertandaTanganForm(request.POST, request.FILES)
        if not form.is_valid():
            for pesan in form.errors.get("berkas", []):
                messages.error(request, f"PDF bertanda tangan v{versi} belum diupload: {pesan}")
            return _kembali(request, kredensial)
        try:
            dokumen = services.upload_pdf_bertanda_tangan(export, form.cleaned_data["berkas"], oleh=aktor_untuk(request))
        except ValidationError as exc:
            messages.error(request, f"PDF bertanda tangan v{versi} belum diupload: " + " ".join(exc.messages))
            return _kembali(request, kredensial)
        except services.ExportError as exc:
            messages.error(request, str(exc))
            return _kembali(request, kredensial)
        messages.success(
            request,
            f"PDF bertanda tangan untuk export v{versi} berhasil diupload (revisi {dokumen.revisi}, {dokumen.jumlah_halaman} halaman).",
        )
        for p in dokumen.peringatan:
            messages.warning(request, f"PDF bertanda tangan v{versi}: {p}")
        return _kembali(request, kredensial)


class UnduhPDFBertandaTanganView(View):
    http_method_names = ["get"]

    def get(self, request, pk, versi, revisi):
        export = _ambil_export(_ambil(pk), versi)
        dokumen = get_object_or_404(PDFBertandaTangan, export=export, revisi=revisi)
        return _sajikan(dokumen.file, dokumen.nama_file_asli)

