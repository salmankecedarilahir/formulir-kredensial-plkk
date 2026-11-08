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


# Dokumen absensi/daftar hadir FIKTIF (skenario presentasi: dokumen di luar jenis yang didukung, hasil scan/foto).
PESERTA_ABSENSI = (
    ("Andi Contoh", "Staf Kepesertaan", "Hadir"),
    ("Rina Fiktif", "Kepala Bidang", "Hadir"),
    ("Dewi Sampel", "Verifikator", "Izin"),
    ("Joko Ujicoba", "Petugas Pelayanan", "Hadir"),
)
KATA_ABSENSI = ("DAFTAR", "HADIR", "Sosialisasi", "Kredensialing", "Oktober", "2026", "Jabatan", "Kehadiran",
                "Andi", "Rina", "Dewi", "Joko", "Verifikator")  # fmt: skip


def _pdf_absensi(jumlah_halaman=1):
    """PDF digital (reportlab) berisi tabel daftar hadir fiktif; paraf berupa coretan contoh, bukan tanda tangan."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    lebar, tinggi = A4
    for halaman in range(1, jumlah_halaman + 1):
        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(lebar / 2, tinggi - 70, "DAFTAR HADIR")
        c.setFont("Helvetica", 12)
        c.drawCentredString(lebar / 2, tinggi - 92, "Sosialisasi Kredensialing Fasilitas Kesehatan")
        c.drawString(60, tinggi - 125, "Hari/Tanggal : Selasa, 14 Oktober 2026")
        c.drawString(60, tinggi - 143, f"Halaman {halaman} dari {jumlah_halaman}")
        kolom, y, tinggi_baris = [60, 90, 230, 360, 450, 535], tinggi - 180, 34
        baris = len(PESERTA_ABSENSI) + 1
        for r in range(baris + 1):
            c.line(kolom[0], y - r * tinggi_baris, kolom[-1], y - r * tinggi_baris)
        for x in kolom:
            c.line(x, y, x, y - baris * tinggi_baris)
        c.setFont("Helvetica-Bold", 11)
        for x, judul in zip(kolom, ("No", "Nama", "Jabatan", "Kehadiran", "Paraf")):
            c.drawString(x + 5, y - 21, judul)
        c.setFont("Helvetica", 11)
        for r, (nama, jabatan, hadir) in enumerate(PESERTA_ABSENSI, start=1):
            yy = y - r * tinggi_baris - 21
            for x, teks in zip(kolom, (str(r), nama, jabatan, hadir)):
                c.drawString(x + 5, yy, teks)
            if hadir == "Hadir":
                c.line(kolom[4] + 10, yy, kolom[4] + 60, yy + 8)  # paraf contoh (coretan)
        c.showPage()
    c.save()
    return buffer.getvalue()


def _scan(pdf_bytes, dpi, miring=0.0):
    """Render PDF menjadi gambar abu-abu seperti hasil scanner (opsional miring), satu gambar per halaman."""
    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter

    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        halaman = [pdf[i].render(scale=dpi / 72).to_pil().convert("L") for i in range(len(pdf))]
    finally:
        pdf.close()
    if miring:
        halaman = [h.rotate(miring, expand=True, fillcolor=235, resample=Image.BICUBIC) for h in halaman]
    return [h.filter(ImageFilter.GaussianBlur(0.6)) for h in halaman]


def absensi_digital_pdf():
    return _pdf_absensi(1)


def absensi_scan_pdf(jumlah_halaman=1, dpi=150):
    """PDF hasil scan: hanya gambar, TANPA text layer (harus di-OCR)."""
    halaman = _scan(_pdf_absensi(jumlah_halaman), dpi)
    buffer = io.BytesIO()
    halaman[0].save(buffer, format="PDF", resolution=dpi, save_all=True, append_images=halaman[1:])
    return buffer.getvalue()


def absensi_gambar(format_="PNG", dpi=150, miring=0.0, kualitas=75):
    """Foto/scan absensi sebagai JPG/PNG (opsional miring dan berkualitas rendah)."""
    gambar_ = _scan(_pdf_absensi(1), dpi, miring)[0]
    buffer = io.BytesIO()
    if format_ == "JPEG":
        gambar_.convert("RGB").save(buffer, format="JPEG", quality=kualitas)
    else:
        gambar_.save(buffer, format="PNG")
    return buffer.getvalue()


def unggah(nama, isi, content_type="application/octet-stream"):
    return SimpleUploadedFile(nama, isi, content_type=content_type)


def unggah_pdf(nama="izin.pdf", *baris):
    return unggah(nama, pdf_teks(*(baris or ("Dokumen uji fiktif",))), "application/pdf")


def unggah_bukti(kredensial, *jenis, oleh=None):
    """Upload file bukti jawaban Ya FIKTIF (tanpa jenis = lima sertifikat SDM) bila belum ada."""
    from apps.documents import services
    from apps.documents.models import JENIS_BUKTI_SERTIFIKASI, Dokumen

    for j in jenis or JENIS_BUKTI_SERTIFIKASI:
        if not Dokumen.objects.filter(kredensial=kredensial, jenis=j, is_current=True).exists():
            services.upload_dokumen(kredensial=kredensial, jenis=j, berkas=unggah_pdf(f"{j.lower()}.pdf"), oleh=oleh)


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

    def sip_per_dokumen(self):
        """Uji alur SIP per dokumen (konfirmasi tiap file SIP; credential alur daftar dokter lama), bukan Rekap SIP."""
        for target in ("apps.kredensial.legalitas.memakai_rekap_sip", "apps.documents.views.memakai_rekap_sip"):
            patch = mock.patch(target, return_value=False)
            patch.start()
            self.addCleanup(patch.stop)

    def ekstraksi_gagal(self, pesan="Engine uji tidak tersedia."):
        from apps.ocr.engines import EngineTidakTersedia

        self.ekstraktor = EkstraktorPalsu(galat=EngineTidakTersedia(pesan))

    def ekstraksi_error(self):
        self.ekstraktor = EkstraktorPalsu(galat=EkstraksiGagal("PDF tidak dapat dibaca (uji)."))
