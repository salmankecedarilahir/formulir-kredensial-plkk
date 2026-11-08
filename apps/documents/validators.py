"""Validasi file dokumen yang diupload (PDF / JPG / JPEG / PNG).

Urutan pemeriksaan: ada file -> ekstensi -> tidak kosong -> ukuran -> signature
isi (magic bytes) cocok dengan ekstensi -> struktur file dapat dibaca (pypdf /
Pillow) -> SHA-256. Content-type kiriman browser tidak dipercaya. Semua
pemeriksaan selesai SEBELUM ada yang ditulis ke storage.
"""

import hashlib
import re
import unicodedata
import warnings
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError

from .models import TipeFile

EKSTENSI_DIIZINKAN = {"pdf": TipeFile.PDF, "jpg": TipeFile.JPEG, "jpeg": TipeFile.JPEG, "png": TipeFile.PNG}
ACCEPT_HTML = ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
# Excel hanya untuk Rekap SIP Dokter (izinkan_xlsx=True).
EKSTENSI_XLSX = {"xlsx": TipeFile.XLSX}
ACCEPT_HTML_REKAP = f"{ACCEPT_HTML},.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

SIGNATURE = (
    (b"%PDF-", TipeFile.PDF),
    (b"\xff\xd8\xff", TipeFile.JPEG),
    (b"\x89PNG\r\n\x1a\n", TipeFile.PNG),
    (b"PK\x03\x04", TipeFile.XLSX),  # arsip ZIP; isi workbook diperiksa _periksa_xlsx
)

PESAN_FORMAT = "Format file tidak didukung. Gunakan PDF, JPG, JPEG, atau PNG."
PESAN_FORMAT_REKAP = "Format file tidak didukung. Gunakan PDF, JPG, JPEG, PNG, atau Excel (.xlsx)."
XLSX_UKURAN_ISI_MAKS = 50 * 1024 * 1024  # total isi arsip setelah diekstrak: cegah zip bomb


@dataclass(frozen=True)
class InfoFile:
    tipe_file: str
    nama_asli: str
    ukuran: int
    sha256: str


def nama_file_aman(nama, panjang_maks=200):
    """Nama file untuk TAMPILAN saja: tanpa komponen path dan karakter kontrol.

    Tidak pernah dipakai sebagai nama file di disk (lihat storage.nama_file_internal).
    """
    nama = unicodedata.normalize("NFC", str(nama or ""))
    nama = re.split(r"[\\/]", nama)[-1]  # buang ../, C:\..., dst.
    nama = "".join(ch for ch in nama if unicodedata.category(ch)[0] != "C")  # kontrol, format, null
    nama = nama.strip(" .")
    if not nama:
        return "dokumen"
    if len(nama) > panjang_maks:
        dasar, titik, ekstensi = nama.rpartition(".")
        nama = f"{dasar[: panjang_maks - len(ekstensi) - 1]}.{ekstensi}" if titik and len(ekstensi) <= 10 else nama[:panjang_maks]
    return nama


def ekstensi_file(nama):
    dasar, titik, ekstensi = nama.rpartition(".")
    return ekstensi.lower() if titik and dasar else ""


def deteksi_tipe(kepala):
    for signature, tipe in SIGNATURE:
        if kepala.startswith(signature):
            return tipe
    return None


def _baca_kepala(berkas, n=16):
    berkas.seek(0)
    kepala = berkas.read(n)
    berkas.seek(0)
    return kepala


def _periksa_pdf(berkas):
    from pypdf import PdfReader

    berkas.seek(0)
    try:
        reader = PdfReader(berkas, strict=False)
        if reader.is_encrypted:
            # Diterima apa adanya; ekstraksi akan gagal dengan rapi dan admin mengisi data manual.
            return
        jumlah_halaman = len(reader.pages)
    except Exception as exc:  # noqa: BLE001 - pypdf melempar berbagai jenis error untuk file rusak
        raise ValidationError("File PDF rusak atau tidak dapat dibaca.", code="pdf_rusak") from exc
    finally:
        berkas.seek(0)
    if jumlah_halaman < 1:
        raise ValidationError("PDF tidak memiliki halaman.", code="pdf_rusak")


def _periksa_gambar(berkas, tipe):
    from PIL import Image

    berkas.seek(0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(berkas) as gambar:
                format_asli = gambar.format
                lebar, tinggi = gambar.size
                gambar.verify()
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise ValidationError("Resolusi gambar terlalu besar.", code="gambar_terlalu_besar") from exc
    except Exception as exc:  # noqa: BLE001 - Pillow melempar berbagai error untuk file rusak
        raise ValidationError("File gambar rusak atau tidak dapat dibaca.", code="gambar_rusak") from exc
    finally:
        berkas.seek(0)
    if format_asli != tipe or lebar < 1 or tinggi < 1:
        raise ValidationError("File gambar rusak atau tidak dapat dibaca.", code="gambar_rusak")


def _periksa_xlsx(berkas):
    import zipfile

    berkas.seek(0)
    try:
        with zipfile.ZipFile(berkas) as arsip:
            daftar = arsip.infolist()
            if "xl/workbook.xml" not in {info.filename for info in daftar}:
                raise ValidationError("File .xlsx tidak berisi workbook Excel.", code="xlsx_rusak")
            if sum(info.file_size for info in daftar) > XLSX_UKURAN_ISI_MAKS:
                raise ValidationError("Isi file Excel terlalu besar.", code="terlalu_besar")
    except ValidationError:
        raise
    except Exception as exc:  # noqa: BLE001 - zipfile melempar berbagai error untuk file rusak
        raise ValidationError("File Excel rusak atau tidak dapat dibaca.", code="xlsx_rusak") from exc
    finally:
        berkas.seek(0)


def _sha256(berkas):
    digest = hashlib.sha256()
    berkas.seek(0)
    for potongan in berkas.chunks() if hasattr(berkas, "chunks") else iter(lambda: berkas.read(1024 * 1024), b""):
        digest.update(potongan)
    berkas.seek(0)
    return digest.hexdigest()


def periksa_file_upload(berkas, ukuran_maks=None, *, izinkan_xlsx=False):
    """Validasi file upload; kembalikan InfoFile atau lempar ValidationError (pesan Bahasa Indonesia)."""
    if berkas is None:
        raise ValidationError("Pilih file yang akan diupload.", code="wajib")

    nama = nama_file_aman(getattr(berkas, "name", ""))
    ekstensi = ekstensi_file(nama)
    diizinkan = {**EKSTENSI_DIIZINKAN, **EKSTENSI_XLSX} if izinkan_xlsx else EKSTENSI_DIIZINKAN
    if ekstensi not in diizinkan:
        raise ValidationError(PESAN_FORMAT_REKAP if izinkan_xlsx else PESAN_FORMAT, code="format")

    ukuran = getattr(berkas, "size", None)
    if not ukuran:
        raise ValidationError("File kosong (0 byte) tidak dapat diupload.", code="kosong")
    ukuran_maks = ukuran_maks or settings.DOKUMEN_UKURAN_MAKS_BYTE
    if ukuran > ukuran_maks:
        raise ValidationError(
            f"Ukuran file melebihi batas {ukuran_maks // (1024 * 1024)} MB.", code="terlalu_besar"
        )

    tipe = deteksi_tipe(_baca_kepala(berkas))
    if tipe is None or tipe != diizinkan[ekstensi]:
        raise ValidationError(
            f"Isi file tidak sesuai dengan format .{ekstensi}. File mungkin rusak atau bukan PDF/JPG/PNG.",
            code="isi_tidak_sesuai",
        )

    if tipe == TipeFile.PDF:
        _periksa_pdf(berkas)
    elif tipe == TipeFile.XLSX:
        _periksa_xlsx(berkas)
    else:
        _periksa_gambar(berkas, tipe)

    return InfoFile(tipe_file=tipe, nama_asli=nama, ukuran=ukuran, sha256=_sha256(berkas))
