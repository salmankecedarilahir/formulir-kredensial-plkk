from django import forms
from django.conf import settings

from apps.ocr.parsers import TAHUN_MAKS, TAHUN_MIN

from .models import JenisDokumen, VerifikasiDokumen
from .validators import ACCEPT_HTML, ACCEPT_HTML_REKAP, periksa_file_upload

FORMAT_TANGGAL_INPUT = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"]  # selalu hari-bulan; tidak pernah bulan/hari


class UploadDokumenForm(forms.Form):
    """Upload satu file dokumen. Validasi isi file ada di validators.periksa_file_upload."""

    berkas = forms.FileField(
        label="File (PDF/JPG/JPEG/PNG)",
        widget=forms.ClearableFileInput(attrs={"accept": ACCEPT_HTML}),
        error_messages={"required": "Pilih file yang akan diupload.", "empty": "File kosong (0 byte) tidak dapat diupload."},
        allow_empty_file=True,  # file kosong ditolak oleh validator dengan pesan yang konsisten
    )

    def __init__(self, *args, izinkan_xlsx=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.izinkan_xlsx = izinkan_xlsx  # hanya Rekap SIP Dokter
        if izinkan_xlsx:
            self.fields["berkas"].widget.attrs["accept"] = ACCEPT_HTML_REKAP
        # Dibaca static/js/batas_upload.js: file di atas batas ditolak di browser dengan pesan yang sama dengan server,
        # karena di Vercel body di atas 4,5 MB ditolak platform (HTTP 413) sebelum sampai ke aplikasi.
        self.fields["berkas"].widget.attrs["data-maks-byte"] = settings.DOKUMEN_UKURAN_MAKS_BYTE

    def clean_berkas(self):
        berkas = self.cleaned_data["berkas"]
        self.info_file = periksa_file_upload(berkas, izinkan_xlsx=self.izinkan_xlsx)
        return berkas


def _field_tanggal(nama):
    model_field = VerifikasiDokumen._meta.get_field(nama)
    return forms.DateField(
        label=model_field.verbose_name[:1].upper() + model_field.verbose_name[1:],
        required=False,
        input_formats=FORMAT_TANGGAL_INPUT,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )


class KonfirmasiDokumenForm(forms.Form):
    """Field hasil ekstraksi yang dapat dikoreksi admin sebelum dikonfirmasi (VERIFIED).

    Izin Operasional: nomor + tanggal berakhir wajib. SIP: nama dokter + nomor + tanggal
    berakhir wajib. Tanggal berakhir adalah field kritis: tanpa tanggal yang dapat
    dipastikan dari dokumen, dokumen tidak dapat dikonfirmasi dan tetap NEEDS_REVIEW
    (tidak ada pilihan "berlaku tanpa batas waktu"). Durasi yang terdeteksi ("berlaku 5 tahun")
    tidak dihitung menjadi tanggal dan tidak diisikan otomatis; admin mengisi tanggal final sendiri.
    """

    use_required_attribute = False

    nama_dokter = forms.CharField(label="Nama dokter", max_length=150, required=False)
    nomor = forms.CharField(label="Nomor", max_length=150, required=False)
    tanggal_terbit = _field_tanggal("tanggal_terbit")
    tanggal_mulai_berlaku = _field_tanggal("tanggal_mulai_berlaku")
    tanggal_berakhir = _field_tanggal("tanggal_berakhir")

    FIELD_PER_JENIS = {
        JenisDokumen.IZIN_OPERASIONAL: ("nomor", "tanggal_terbit", "tanggal_mulai_berlaku", "tanggal_berakhir"),
        JenisDokumen.SIP: ("nama_dokter", "nomor", "tanggal_terbit", "tanggal_berakhir"),
    }
    WAJIB_PER_JENIS = {
        JenisDokumen.IZIN_OPERASIONAL: ("nomor", "tanggal_berakhir"),
        JenisDokumen.SIP: ("nama_dokter", "nomor", "tanggal_berakhir"),
    }

    def __init__(self, *args, jenis, **kwargs):
        super().__init__(*args, **kwargs)
        self.jenis = jenis
        for nama in list(self.fields):
            if nama not in self.FIELD_PER_JENIS[jenis]:
                del self.fields[nama]
        for nama in self.WAJIB_PER_JENIS[jenis]:
            self.fields[nama].required = True
            self.fields[nama].wajib = True
            self.fields[nama].error_messages["required"] = "Wajib diisi sebelum konfirmasi."
        self.fields["tanggal_berakhir"].label = "Tanggal berakhir / berlaku sampai"
        self.fields["tanggal_berakhir"].error_messages["required"] = (
            "Wajib diisi sebelum konfirmasi. Bila tanggal berakhir belum dapat dipastikan dari dokumen, "
            "jangan konfirmasi: dokumen tetap perlu review dan tidak dapat menjadi dasar jawaban Ya."
        )
        self.fields["nomor"].label = "Nomor izin" if jenis == JenisDokumen.IZIN_OPERASIONAL else "Nomor SIP"

    def clean(self):
        cleaned = super().clean()
        for nama in ("tanggal_terbit", "tanggal_mulai_berlaku", "tanggal_berakhir"):
            tanggal = cleaned.get(nama)
            if tanggal and not TAHUN_MIN <= tanggal.year <= TAHUN_MAKS:
                self.add_error(nama, f"Tahun harus antara {TAHUN_MIN} dan {TAHUN_MAKS}; periksa hasil OCR.")
        terbit = cleaned.get("tanggal_terbit")
        mulai = cleaned.get("tanggal_mulai_berlaku")
        berakhir = cleaned.get("tanggal_berakhir")
        for nama in ("nomor", "nama_dokter"):
            if nama in self.fields and nama in cleaned and not (cleaned[nama] or "").strip():
                self.add_error(nama, "Wajib diisi sebelum konfirmasi.")
        if berakhir and mulai and mulai > berakhir:
            self.add_error("tanggal_mulai_berlaku", "Tanggal mulai berlaku tidak boleh setelah tanggal berakhir.")
        if berakhir and terbit and terbit > berakhir:
            self.add_error("tanggal_terbit", "Tanggal terbit tidak boleh setelah tanggal berakhir.")
        return cleaned
