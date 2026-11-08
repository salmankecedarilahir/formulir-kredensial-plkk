"""Aksi dokumen legalitas. Semua URL bersarang di bawah kredensial:

    /kredensial/<pk>/legalitas/dokumen/<jenis>/upload/   upload baru (izin: menggantikan izin current)
    /kredensial/<pk>/legalitas/dokumen/<dok>/ganti/      upload ulang dokumen tertentu
    /kredensial/<pk>/legalitas/dokumen/<dok>/proses/     jalankan ulang ekstraksi/OCR lokal (opsional: paksa OCR)
    /kredensial/<pk>/legalitas/dokumen/<dok>/konfirmasi/ simpan koreksi admin -> VERIFIED
    /kredensial/<pk>/legalitas/dokumen/<dok>/unduh/      baca file (tanpa login; semua jenis, termasuk
                                                         daftar dokter dari halaman SDM)

Dipakai Aspek Legalitas RS dan Formulir Pratama (Izin Operasional, SIP, NPWP, BPJS Ketenagakerjaan); setelah aksi,
pengguna kembali ke halaman asalnya. Kredensial Pratama hanya dapat diubah selama formulirnya dapat diedit.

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
from apps.faskes.klasifikasi import FORMULIR_PRATAMA
from apps.kredensial.legalitas import memakai_rekap_sip
from apps.kredensial.views import _ambil_kredensial, render_legalitas, tolak_bila_formulir_terkunci
from apps.sdm import rekap

from . import services
from .forms import KonfirmasiDokumenForm, UploadDokumenForm
from .masa_berlaku import StatusBerlaku
from .models import JENIS_BUKTI_LEGALITAS, JENIS_LEGALITAS, SLUG_BUKTI, Dokumen, JenisDokumen, StatusEkstraksi

logger = logging.getLogger(__name__)

PESAN_STORAGE_GAGAL = "File tidak dapat dibaca dari penyimpanan saat ini. Silakan coba lagi beberapa saat lagi."

LEVEL_PESAN = {"success": messages.SUCCESS, "warning": messages.WARNING}

JENIS_DARI_SLUG = {"izin-operasional": JenisDokumen.IZIN_OPERASIONAL, "sip": JenisDokumen.SIP}
PREFIX_UPLOAD = {JenisDokumen.IZIN_OPERASIONAL: "izin", JenisDokumen.SIP: "sip"}
JENIS_BUKTI_DARI_SLUG = {slug: jenis for jenis, slug in SLUG_BUKTI.items()}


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


def _pratama(kredensial):
    return kredensial.jenis_formulir == FORMULIR_PRATAMA


def _url_halaman(kredensial, anchor="", query=""):
    """Halaman asal aksi dokumen: Aspek Legalitas RS atau Formulir Pratama."""
    url = reverse("pratama:formulir" if _pratama(kredensial) else "kredensial:legalitas", args=[kredensial.pk])
    return f"{url}{query}{f'#{anchor}' if anchor else ''}"


def _kembali(kredensial, dokumen=None):
    return redirect(_url_halaman(kredensial, f"dokumen-{dokumen.pk}" if dokumen else ""))


def _galat_form(request, kredensial, pesan, form, *, anchor="", pesan_rs=True, **render_kwargs):
    """Form dokumen tidak valid: RS menampilkan ulang Aspek Legalitas dengan galat di kartu dokumen; Formulir Pratama
    kembali ke formulir dengan pesan galat (isian formulir tersimpan lewat simpan otomatis)."""
    if not _pratama(kredensial):
        if pesan_rs:
            messages.error(request, pesan)
        return render_legalitas(request, kredensial, **render_kwargs)
    rincian = " ".join(" ".join(galat) for galat in form.errors.values())
    messages.error(request, f"{pesan} {rincian}".strip())
    return redirect(_url_halaman(kredensial, anchor))


class _AksiDokumenView(View):
    http_method_names = ["post"]

    def dispatch(self, request, pk, **kwargs):
        self.kredensial = _ambil_kredensial(pk, semua_formulir=True)
        if _pratama(self.kredensial):
            from apps.pratama.services import boleh_edit

            if not boleh_edit(self.kredensial):
                raise Http404("Pengisian Pratama tidak aktif atau klasifikasi berubah.")
        terkunci = tolak_bila_formulir_terkunci(request, self.kredensial)
        if terkunci and request.method == "POST":
            return terkunci
        return super().dispatch(request, pk, **kwargs)

    def _upload_lalu_proses(self, request, *, jenis, prefix, menggantikan=None):
        form = UploadDokumenForm(request.POST, request.FILES, prefix=prefix)
        if not form.is_valid():
            return _galat_form(request, self.kredensial, "File belum diupload. Periksa pesan pada kolom upload.", form,
                               anchor=f"dokumen-{menggantikan.pk}" if menggantikan else "", form_upload={prefix: form})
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
            return _galat_form(request, self.kredensial, "File belum diupload.", form, pesan_rs=False,
                               form_upload={prefix: form})
        except services.DokumenError as exc:
            messages.error(request, str(exc))
            return _kembali(self.kredensial)

        if jenis == JenisDokumen.SIP and memakai_rekap_sip(self.kredensial):
            if menggantikan is not None:
                rekap.hapus_baris_dokumen(menggantikan)
            return baca_sip_lalu_kembali(request, dokumen, pesan_awal="File SIP berhasil diupload.")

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


def baca_sip_lalu_kembali(request, dokumen, *, pesan_awal="", ulang_gagal=False, kembali="legalitas"):
    """Baca satu batch halaman SIP untuk Rekap SIP Dokter, beri pesan kemajuan, lalu kembali ke halaman asal.

    Bila masih ada halaman tersisa dan batch ini membaca halaman, URL kembali membawa `?baca=<dokumen>` sehingga
    halaman melanjutkan baca otomatis (static/js/formulir.js); tanpa kemajuan, pembacaan berhenti.
    """
    kredensial = dokumen.kredensial
    try:
        hasil = rekap.baca_sip(dokumen, oleh=aktor_untuk(request), ulang_gagal=ulang_gagal)
    except rekap.SDMError as exc:
        messages.error(request, f"{pesan_awal} {exc}".strip())
        return _kembali_baca(kredensial, dokumen, kembali)
    dokumen = Dokumen.objects.prefetch_related("hasil_ekstraksi").get(pk=dokumen.pk)
    info = rekap.info_baca(dokumen)
    lanjut = False
    if hasil is None:
        messages.info(request, f"{pesan_awal} Semua halaman SIP sudah dibaca.".strip())
    elif hasil.status != StatusEkstraksi.BERHASIL and not hasil.jumlah_halaman:
        messages.warning(request, f"{pesan_awal} {hasil.pesan} Data dokter dapat diisi manual pada Rekap SIP Dokter.".strip())
    else:
        teks = f"{info['dibaca']} dari {info['total']} halaman dibaca, {info['terbaca']} SIP terbaca."
        if info["sisa"]:
            lanjut = True
            teks += f" Sisa {info['sisa']} halaman sedang dibaca bertahap."
        elif info["halaman_gagal"]:
            teks += f" {len(info['halaman_gagal'])} halaman tanpa data dapat diisi manual pada Rekap SIP Dokter."
        if hasil.status != StatusEkstraksi.BERHASIL and hasil.pesan:
            teks += f" {hasil.pesan}"
        level = messages.WARNING if hasil.status != StatusEkstraksi.BERHASIL else messages.SUCCESS
        messages.add_message(request, level, f"{pesan_awal} {teks}".strip())
    return _kembali_baca(kredensial, dokumen, kembali, lanjut=lanjut)


def _kembali_baca(kredensial, dokumen, kembali, *, lanjut=False):
    """Kembali ke tabel Rekap SIP Dokter (`kembali="sdm"`) atau kartu SIP; Formulir Pratama memuat keduanya."""
    anchor = "rekap-sip" if kembali == "sdm" else f"dokumen-{dokumen.pk}"
    query = f"?baca={dokumen.pk}" if lanjut else ""
    if kembali == "sdm" and not _pratama(kredensial):
        return redirect(f"{reverse('sdm:sdm', args=[kredensial.pk])}{query}#{anchor}")
    return redirect(_url_halaman(kredensial, anchor, query))


class BacaSipView(_AksiDokumenView):
    """Lanjutkan baca SIP per halaman (batch berikutnya) atau baca ulang halaman tanpa data."""

    def post(self, request, pk, dok):
        dokumen = get_object_or_404(
            Dokumen.objects.select_related("kredensial").prefetch_related("hasil_ekstraksi"),
            kredensial=self.kredensial, pk=dok, jenis=JenisDokumen.SIP,
        )
        kembali = "sdm" if request.POST.get("kembali") == "sdm" else "legalitas"
        return baca_sip_lalu_kembali(request, dokumen, ulang_gagal=request.POST.get("ulang") == "1", kembali=kembali)


class UploadBuktiView(_AksiDokumenView):
    """Upload bukti jawaban Ya (NPWP, BPJS Ketenagakerjaan, sertifikat SDM): file disimpan apa adanya, tanpa OCR,
    dan dilampirkan pada PDF export. Upload ulang menggantikan file sebelumnya (file lama tetap tersimpan)."""

    def post(self, request, pk, jenis):
        jenis_dokumen = JENIS_BUKTI_DARI_SLUG.get(jenis)
        legalitas_ = jenis_dokumen in JENIS_BUKTI_LEGALITAS
        # Formulir Pratama hanya punya bukti legalitas (NPWP, BPJS Ketenagakerjaan), tanpa sertifikasi SDM.
        if jenis_dokumen is None or (_pratama(self.kredensial) and not legalitas_):
            raise Http404("Jenis dokumen tidak dikenal.")
        if legalitas_:
            tujuan = redirect(_url_halaman(self.kredensial, f"bukti-{jenis}"))
        else:
            tujuan = redirect(f"{reverse('sdm:sdm', args=[self.kredensial.pk])}#bukti-{jenis}")
        form = UploadDokumenForm(request.POST, request.FILES)
        if not form.is_valid():
            pesan = " ".join(" ".join(e) for e in form.errors.values())
            messages.error(request, f"File {JenisDokumen(jenis_dokumen).label} belum diupload. {pesan}")
            return tujuan
        try:
            services.upload_dokumen(
                kredensial=self.kredensial, jenis=jenis_dokumen, berkas=form.cleaned_data["berkas"],
                oleh=aktor_untuk(request),
            )
        except ValidationError as exc:
            messages.error(request, f"File {JenisDokumen(jenis_dokumen).label} belum diupload. {' '.join(exc.messages)}")
            return tujuan
        except services.DokumenError as exc:
            messages.error(request, str(exc))
            return tujuan
        messages.success(request, f"File {JenisDokumen(jenis_dokumen).label} berhasil diupload.")
        return tujuan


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
            return _galat_form(
                request, self.kredensial, "Data dokumen belum dikonfirmasi. Periksa kolom yang bertanda salah.", form,
                anchor=f"dokumen-{dokumen.pk}", form_konfirmasi={dokumen.pk: form},
            )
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
        kredensial = _ambil_kredensial(pk, semua_formulir=True)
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
