"""Fixture SINTETIS untuk test dokumen (semua isi fiktif, dibuat di memori saat test berjalan).

Tidak ada dokumen asli, data pribadi, atau file biner yang di-commit. File yang
diupload test disimpan ke folder temporary (MEDIA_ROOT di-override) yang dihapus
setelah test, dan ekstraksi memakai ekstraktor palsu (bukan OCR engine nyata).
"""

import io
import tempfile
from datetime import date
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.kredensial.tests.base import DataUjiMixin
from apps.ocr.engines import EkstraksiGagal
from apps.ocr.pipeline import HasilMentah

# Tanggal acuan tetap agar aturan kedaluwarsa deterministik.
HARI_INI = date(2026, 10, 7)


def _escape_pdf(teks):
    return teks.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_teks(*baris):
    """PDF 1 halaman dengan text layer (Helvetica) berisi `baris`. Dapat dibaca pypdf."""
    perintah = ["BT", "/F1 11 Tf", "14 TL", "50 800 Td"]
    perintah += [f"({_escape_pdf(b)}) Tj T*" for b in baris]
    perintah.append("ET")
    stream = "\n".join(perintah).encode("latin-1")
    objek = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    keluaran = bytearray(b"%PDF-1.4\n")
    posisi = []
    for nomor, isi in enumerate(objek, start=1):
        posisi.append(len(keluaran))
        keluaran += b"%d 0 obj\n" % nomor + isi + b"\nendobj\n"
    awal_xref = len(keluaran)
    keluaran += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objek) + 1)
    keluaran += b"".join(b"%010d 00000 n \n" % p for p in posisi)
    keluaran += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objek) + 1, awal_xref)
    return bytes(keluaran)


def pdf_tanpa_teks():
    """PDF valid tanpa text layer (mewakili PDF hasil scan / image-only)."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def gambar(format_="PNG", ukuran=(40, 20)):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", ukuran, "white").save(buffer, format=format_)
    return buffer.getvalue()


def unggah(nama, isi, content_type="application/octet-stream"):
    return SimpleUploadedFile(nama, isi, content_type=content_type)


def unggah_pdf(nama="izin.pdf", *baris):
    return unggah(nama, pdf_teks(*(baris or ("Dokumen uji fiktif",))), "application/pdf")


def teks_izin(berakhir=date(2030, 12, 31), nomor="503/0001/IO/UJI/2025"):
    """Teks Surat Izin Operasional FIKTIF."""
    return (
        "PEMERINTAH PROVINSI CONTOH (FIKTIF)\n"
        "KEPUTUSAN KEPALA DINAS CONTOH\n"
        f"NOMOR : {nomor}\n"
        "TENTANG IZIN OPERASIONAL RUMAH SAKIT ALFA (FIKTIF)\n"
        "Menimbang Undang-Undang Nomor 1 Tahun 2000 tentang Contoh\n"
        f"Izin ini berlaku mulai tanggal 1 Januari 2025 sampai dengan tanggal {berakhir.day} "
        f"{['Januari','Februari','Maret','April','Mei','Juni','Juli','Agustus','September','Oktober','November','Desember'][berakhir.month - 1]} "
        f"{berakhir.year}.\n"
        "Ditetapkan di Kota Contoh\npada tanggal 2 Desember 2024\n"
    )


def teks_sip(nama="dr. Contoh Fiktif", berakhir=date(2029, 6, 30), nomor="446/0001/SIP/UJI/2024"):
    """Teks SIP FIKTIF."""
    return (
        "SURAT IZIN PRAKTIK DOKTER (FIKTIF)\n"
        f"Nomor SIP : {nomor}\n"
        f"Nama : {nama}\n"
        "Tempat praktik : RS Alfa (fiktif)\n"
        f"Berlaku s.d. {berakhir.strftime('%d-%m-%Y')}\n"
        "Tgl terbit: 01/07/2024\n"
    )


# Masa berlaku hanya berupa durasi (FIKTIF). Sistem TIDAK menghitung tanggal berakhir darinya.
TEKS_DURASI_DENGAN_DASAR = (
    "KEPUTUSAN KEPALA DINAS CONTOH (FIKTIF)\n"
    "NOMOR : 503/0002/IO/UJI/2023\n"
    "Izin berlaku mulai tanggal 10 Januari 2025.\n"
    "Izin ini berlaku selama 5 (lima) tahun.\n"
)
TANGGAL_DASAR_DURASI = date(2025, 1, 10)
TEKS_DURASI_TANPA_DASAR = (
    "KEPUTUSAN KEPALA DINAS CONTOH (FIKTIF)\n"
    "NOMOR : 503/0003/IO/UJI/2023\n"
    "Izin ini berlaku 5 (lima) tahun.\n"
)


class EkstraktorPalsu:
    """Pengganti EkstraktorLokal: deterministik, tanpa OCR engine nyata."""

    def __init__(self, teks="", metode="TEXT_LAYER_PDF", engine="ekstraktor-palsu 1.0", confidence=None, galat=None):
        self.teks = teks
        self.metode = metode
        self.engine = engine
        self.confidence = confidence
        self.galat = galat
        self.panggilan = []

    def ekstrak(self, path, tipe_file, *, paksa_ocr=False):
        self.panggilan.append((path, tipe_file))
        self.paksa_ocr = paksa_ocr
        if self.galat is not None:
            raise self.galat
        return HasilMentah(self.teks, self.metode, self.engine, self.confidence, 1)


class DokumenTestMixin(DataUjiMixin):
    """MEDIA_ROOT temporary + ekstraktor palsu + tanggal hari ini tetap (HARI_INI)."""

    hari_ini = HARI_INI

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory(prefix="plkk-test-storage-")
        self.addCleanup(tmp.cleanup)
        self.media_root = tmp.name
        pengaturan = override_settings(MEDIA_ROOT=self.media_root)
        pengaturan.enable()
        self.addCleanup(pengaturan.disable)

        self.ekstraktor = EkstraktorPalsu(teks=teks_izin())
        patch_ekstraktor = mock.patch(
            "apps.documents.services.buat_ekstraktor", side_effect=lambda *args, **kwargs: self.ekstraktor
        )
        patch_ekstraktor.start()
        self.addCleanup(patch_ekstraktor.stop)

        if self.hari_ini is not None:
            patch_tanggal = mock.patch("apps.documents.masa_berlaku.hari_ini", return_value=self.hari_ini)
            patch_tanggal.start()
            self.addCleanup(patch_tanggal.stop)

    def ekstraksi_gagal(self, pesan="Engine uji tidak tersedia."):
        from apps.ocr.engines import EngineTidakTersedia

        self.ekstraktor = EkstraktorPalsu(galat=EngineTidakTersedia(pesan))

    def ekstraksi_error(self):
        self.ekstraktor = EkstraktorPalsu(galat=EkstraksiGagal("PDF tidak dapat dibaca (uji)."))
