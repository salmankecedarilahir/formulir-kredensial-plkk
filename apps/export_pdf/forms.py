from django import forms


class UploadPDFBertandaTanganForm(forms.Form):
    """Upload satu PDF bertanda tangan. Validasi isi file ada di validators.periksa_pdf_bertanda_tangan."""

    berkas = forms.FileField(
        label="PDF bertanda tangan (hasil scan)",
        widget=forms.ClearableFileInput(attrs={"accept": ".pdf,application/pdf"}),
        error_messages={"required": "Pilih file PDF bertanda tangan yang akan diupload."},
        allow_empty_file=True,  # file kosong ditolak validator dengan pesan yang konsisten
    )
