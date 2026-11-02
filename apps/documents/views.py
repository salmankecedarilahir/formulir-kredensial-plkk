"""Aksi dokumen legalitas. Semua URL bersarang di bawah kredensial:

    /kredensial/<pk>/legalitas/dokumen/<jenis>/upload/   upload baru (izin: menggantikan izin current)
    /kredensial/<pk>/legalitas/dokumen/<dok>/ganti/      upload ulang dokumen tertentu
    /kredensial/<pk>/legalitas/dokumen/<dok>/proses/     jalankan ulang ekstraksi/OCR lokal (opsional: paksa OCR)
    /kredensial/<pk>/legalitas/dokumen/<dok>/konfirmasi/ simpan koreksi admin -> VERIFIED
    /kredensial/<pk>/legalitas/dokumen/<dok>/unduh/      baca file (tanpa login; semua jenis, termasuk
                                                         daftar dokter dari halaman SDM)

Kepemilikan selalu dari URL: dokumen dicari dengan pk DAN kredensial-nya, sehingga
dokumen kredensial lain menghasilkan 404. Nilai `kredensial`/`dokumen` di body POST
tidak pernah dibaca. Tanpa autentikasi pengguna (aplikasi demo).
"""

import logging

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views import View

from apps.accounts.aktor import aktor_untuk
from apps.kredensial.views import _ambil_kredensial, render_legalitas, tolak_bila_formulir_terkunci

from . import services
from .forms import KonfirmasiDokumenForm, UploadDokumenForm
from .masa_berlaku import StatusBerlaku
from .models import JENIS_LEGALITAS, Dokumen, JenisDokumen, StatusEkstraksi

logger = logging.getLogger(__name__)

PESAN_STORAGE_GAGAL = "File tidak dapat dibaca dari penyimpanan saat ini. Silakan coba lagi beberapa saat lagi."

LEVEL_PESAN = {"success": messages.SUCCESS, "warning": messages.WARNING}

JENIS_DARI_SLUG = {"izin-operasional": JenisDokumen.IZIN_OPERASIONAL, "sip": JenisDokumen.SIP}
PREFIX_UPLOAD = {JenisDokumen.IZIN_OPERASIONAL: "izin", JenisDokumen.SIP: "sip"}


def respons_storage_gagal(exc):
    """503 yang jelas bila storage gagal dibaca (bukan "tidak ada": itu 404). Hanya nama kelas galat yang dicatat."""
    logger.error("Unduhan gagal: storage tidak dapat dibaca (%s).", type(exc).__name__)
    respons = HttpResponse(PESAN_STORAGE_GAGAL, status=503, content_type="text/plain; charset=utf-8")
    respons["Retry-After"] = "30"
    respons["Cache-Control"] = "no-store, private"
    return respons


def _ambil_dokumen(kredensial, dok, *, jenis=JENIS_LEGALITAS):
    """Dokumen milik kredensial di URL. Aksi legalitas hanya untuk Izin Operasional/SIP
    (daftar dokter dikelola halaman SDM); unduh menerima semua jenis (`jenis=None`)."""
    dokumen = Dokumen.objects.select_related("kredensial").filter(kredensial=kredensial)
    if jenis is not None:
        dokumen = dokumen.filter(jenis__in=jenis)
    return get_object_or_404(dokumen, pk=dok)


def _kembali(kredensial, dokumen=None):
    url = reverse("kredensial:legalitas", args=[kredensial.pk])
    return redirect(f"{url}#dokumen-{dokumen.pk}" if dokumen else url)


class _AksiDokumenView(View):
    http_method_names = ["post"]

    def dispatch(self, request, pk, **kwargs):
        self.kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, self.kredensial)
        if terkunci and request.method == "POST":
            return terkunci
        return super().dispatch(request, pk, **kwargs)

    def _upload_lalu_proses(self, request, *, jenis, prefix, menggantikan=None):
        form = UploadDokumenForm(request.POST, request.FILES, prefix=prefix)
        if not form.is_valid():
            messages.error(request, "File belum diupload. Periksa pesan pada kolom upload.")
            return render_legalitas(request, self.kredensial, form_upload={prefix: form})
        try:
            dokumen = services.upload_dokumen(
                kredensial=self.kredensial,
                jenis=jenis,
                berkas=form.cleaned_data["berkas"],
                oleh=aktor_untuk(request),
                menggantikan=menggantikan,
            )
        except ValidationError as exc:  # lapis kedua validasi file (tidak seharusnya terjadi setelah form valid)
            form.add_error("berkas", exc)
            return render_legalitas(request, self.kredensial, form_upload={prefix: form})
        except services.DokumenError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)

        # Ekstraksi lokal langsung dijalankan setelah file tersimpan & tercatat; kegagalannya
        # tidak menghapus file (dokumen tetap ada untuk diisi manual).
        hasil = services.proses_ekstraksi(dokumen)
        level, pesan = services.pesan_hasil_ekstraksi(dokumen, hasil)
        if hasil.status == StatusEkstraksi.BERHASIL:
            pesan = f"File berhasil diupload dan {pesan[0].lower()}{pesan[1:]}"
        elif hasil.pesan != services.PESAN_TEKS_TIDAK_TERBACA:  # pesan itu sudah menyebut file berhasil diunggah
            pesan = f"File berhasil diupload. {pesan}"
        messages.add_message(request, LEVEL_PESAN[level], pesan)
        return _kembali(self.kredensial, dokumen)


class UploadDokumenView(_AksiDokumenView):
    def post(self, request, pk, jenis):
        jenis_dokumen = JENIS_DARI_SLUG.get(jenis)
        if jenis_dokumen is None:
            raise Http404("Jenis dokumen tidak dikenal.")
        return self._upload_lalu_proses(request, jenis=jenis_dokumen, prefix=PREFIX_UPLOAD[jenis_dokumen])


class GantiDokumenView(_AksiDokumenView):
    def post(self, request, pk, dok):
        dokumen = _ambil_dokumen(self.kredensial, dok)
        if not dokumen.is_current:
            messages.error(request, "Dokumen ini sudah digantikan; pilih dokumen yang aktif.")
            return _kembali(self.kredensial)
        return self._upload_lalu_proses(request, jenis=dokumen.jenis, prefix=f"ganti{dokumen.pk}", menggantikan=dokumen)


class ProsesUlangDokumenView(_AksiDokumenView):
    def post(self, request, pk, dok):
        dokumen = _ambil_dokumen(self.kredensial, dok)
        try:
            hasil = services.proses_ekstraksi(dokumen, paksa_ocr=request.POST.get("paksa_ocr") == "1")
        except services.DokumenError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial, dokumen)
        level, pesan = services.pesan_hasil_ekstraksi(dokumen, hasil)
        if hasil.status == StatusEkstraksi.BERHASIL:
            pesan = f"Ekstraksi ulang selesai. {pesan}"
        messages.add_message(request, LEVEL_PESAN[level], pesan)
        return _kembali(self.kredensial, dokumen)


class KonfirmasiDokumenView(_AksiDokumenView):
    def post(self, request, pk, dok):
        dokumen = _ambil_dokumen(self.kredensial, dok)
        form = KonfirmasiDokumenForm(request.POST, jenis=dokumen.jenis, prefix=f"dok{dokumen.pk}")
        if not form.is_valid():
            messages.error(request, "Data dokumen belum dikonfirmasi. Periksa kolom yang bertanda salah.")
            return render_legalitas(request, self.kredensial, form_konfirmasi={dokumen.pk: form})
        try:
            services.konfirmasi_dokumen(dokumen, form.cleaned_data, oleh=aktor_untuk(request))
        except services.DokumenError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial, dokumen)

        dokumen = _ambil_dokumen(self.kredensial, dok)
        if dokumen.status_berlaku() == StatusBerlaku.EXPIRED:
            butir = "Butir 1 wajib dijawab Tidak." if dokumen.jenis == JenisDokumen.IZIN_OPERASIONAL else (
                "SIP kedaluwarsa tidak dapat menjadi dasar jawaban Ya."
            )
            messages.warning(request, f"Data dokumen dikonfirmasi, tetapi dokumen sudah KEDALUWARSA. {butir}")
        else:
            messages.success(request, "Data dokumen berhasil dikonfirmasi (terverifikasi).")
        return _kembali(self.kredensial, dokumen)


class UnduhDokumenView(View):
    """Sajikan file dokumen hanya bila milik kredensial di URL."""

    http_method_names = ["get"]

    def get(self, request, pk, dok):
        kredensial = _ambil_kredensial(pk)
        dokumen = _ambil_dokumen(kredensial, dok, jenis=None)
        try:
            berkas = dokumen.file.open("rb")
        except (FileNotFoundError, ValueError) as exc:
            raise Http404("File dokumen tidak ditemukan di storage.") from exc
        except OSError as exc:  # storage/SDK gagal (bukan "tidak ada"): jangan jadi HTTP 500 mentah
            return respons_storage_gagal(exc)
        response = FileResponse(
            berkas, content_type=dokumen.content_type, as_attachment=False, filename=dokumen.nama_file_asli
        )
        response["Cache-Control"] = "no-store, private"
        response["X-Content-Type-Options"] = "nosniff"
        return response
