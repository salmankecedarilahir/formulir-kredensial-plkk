"""Validasi upload PDF bertanda tangan (hasil scan setelah ditandatangani manual).

Memakai validasi upload Tahap 3 (apps.documents.validators.periksa_file_upload: ekstensi, file kosong,
ukuran, magic bytes "%PDF-", struktur dapat dibaca pypdf, SHA-256) dengan dua pembatasan tambahan:
hanya PDF, dan PDF harus dapat dibuka serta memiliki jumlah halaman yang masuk akal. Content-type
kiriman browser tidak dipercaya. Semua pemeriksaan selesai SEBELUM ada yang ditulis ke storage.

Keaslian tanda tangan manusia TIDAK diperiksa (di luar cakupan); jumlah halaman yang berbeda dari PDF
hasil export hanya menjadi PERINGATAN (dicatat), bukan dianggap sama diam-diam.
"""

from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError

from apps.documents.models import TipeFile
from apps.documents.validators import ekstensi_file, nama_file_aman, periksa_file_upload

PESAN_HANYA_PDF = "Hanya file PDF yang dapat diupload sebagai PDF bertanda tangan."


@dataclass(frozen=True)
class InfoPDF:
    nama_asli: str
    ukuran: int
    sha256: str
    jumlah_halaman: int


def hitung_halaman_pdf(berkas):
    """Jumlah halaman PDF; PDF terenkripsi hanya diterima bila terbuka tanpa password."""
    from pypdf import PdfReader

    berkas.seek(0)
    try:
        reader = PdfReader(berkas, strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValidationError(
                "PDF dilindungi password sehingga tidak dapat dibuka. Simpan ulang hasil scan tanpa password.",
                code="pdf_terkunci",
            )
        jumlah = len(reader.pages)
        for halaman in reader.pages:  # pastikan setiap halaman benar-benar dapat dibaca
            halaman.mediabox  # noqa: B018
    except ValidationError:
        raise
    except Exception as exc:  # noqa: BLE001 - pypdf melempar berbagai error untuk file rusak
        raise ValidationError("File PDF rusak atau tidak dapat dibuka.", code="pdf_rusak") from exc
    finally:
        berkas.seek(0)
    return jumlah


def periksa_pdf_bertanda_tangan(berkas):
    """Validasi file; kembalikan InfoPDF atau lempar ValidationError (pesan Bahasa Indonesia)."""
    if berkas is None:
        raise ValidationError("Pilih file PDF bertanda tangan yang akan diupload.", code="wajib")
    if ekstensi_file(nama_file_aman(getattr(berkas, "name", ""))) != "pdf":
        raise ValidationError(PESAN_HANYA_PDF, code="format")
    info = periksa_file_upload(berkas, ukuran_maks=settings.PDF_BERTANDA_TANGAN_UKURAN_MAKS_BYTE)
    if info.tipe_file != TipeFile.PDF:  # penjaga: ekstensi .pdf sudah dicocokkan dengan magic bytes
        raise ValidationError(PESAN_HANYA_PDF, code="format")
    jumlah = hitung_halaman_pdf(berkas)
    if jumlah < 1:
        raise ValidationError("PDF tidak memiliki halaman.", code="pdf_rusak")
    maks = settings.PDF_BERTANDA_TANGAN_MAKS_HALAMAN
    if jumlah > maks:
        raise ValidationError(
            f"PDF memiliki {jumlah} halaman (maks. {maks}); formulir resmi hanya 4 halaman. Periksa file yang dipilih.",
            code="halaman_tidak_wajar",
        )
    return InfoPDF(nama_asli=info.nama_asli, ukuran=info.ukuran, sha256=info.sha256, jumlah_halaman=jumlah)
