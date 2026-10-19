"""Pipeline ekstraksi lokal: file -> teks mentah.

    PDF   : text layer (pypdf) -> bila tidak usable (PDF hasil scan) -> render + OCR lokal
    JPEG/PNG : OCR lokal

Kelas `EkstraktorLokal` adalah adapter default yang dipakai layer dokumen
(`settings.OCR_EKSTRAKTOR`). Antarmukanya cukup satu method
`ekstrak(path, tipe_file, *, paksa_ocr=False) -> HasilMentah`, sehingga test memakai
ekstraktor palsu dan engine lain (tetap lokal) dapat ditambahkan tanpa mengubah
business logic. `paksa_ocr=True` melewati text layer PDF (dipilih admin untuk PDF
scan yang hanya memiliki sedikit teks digital, mis. catatan tanda tangan elektronik).
"""

from dataclasses import dataclass

from django.conf import settings

from .engines import EkstraksiGagal, OcrDinonaktifkan, PdfTextLayer, TesseractCli, render_halaman_pdf

# Nilai yang sama dengan pilihan di apps.documents.models (dicek oleh test).
TIPE_PDF, TIPE_JPEG, TIPE_PNG = "PDF", "JPEG", "PNG"
METODE_TEXT_LAYER_PDF = "TEXT_LAYER_PDF"
METODE_OCR_LOKAL = "OCR_LOKAL"


@dataclass(frozen=True)
class HasilMentah:
    teks: str
    metode: str
    engine: str
    confidence: float | None = None
    jumlah_halaman: int | None = None


def bersihkan_nul(teks):
    """Buang HANYA karakter NUL (U+0000) dari teks hasil ekstraksi; karakter lain tidak disentuh.

    PostgreSQL menolak NUL pada kolom teks/JSON (DataError), sedangkan SQLite menerimanya. Text layer PDF dan keluaran
    OCR dapat memuat NUL, sehingga teks wajib dibersihkan SEBELUM diparse dan disimpan sebagai HasilEkstraksi.
    """
    return (teks or "").replace("\x00", "")


def teks_usable(teks, minimal_karakter):
    """Text layer dianggap usable bila memuat cukup huruf/angka (PDF scan biasanya kosong)."""
    return sum(ch.isalnum() for ch in teks or "") >= minimal_karakter


def _rata_rata(nilai):
    nilai = [n for n in nilai if n is not None]
    return round(sum(nilai) / len(nilai), 1) if nilai else None


class EkstraktorLokal:
    def __init__(self, engine_ocr=None, pdf_text_layer=None, *, maks_halaman=None, dpi=None, minimal_karakter=None):
        if engine_ocr is None and getattr(settings, "OCR_DINONAKTIFKAN", False):
            engine_ocr = OcrDinonaktifkan()  # mode demo: Tesseract tidak dijalankan sama sekali
        self.engine_ocr = engine_ocr or TesseractCli(
            perintah=settings.OCR_TESSERACT_CMD,
            bahasa=settings.OCR_TESSERACT_BAHASA,
            timeout_detik=settings.OCR_TIMEOUT_DETIK,
        )
        self.pdf_text_layer = pdf_text_layer or PdfTextLayer()
        self.maks_halaman = maks_halaman or settings.OCR_MAKS_HALAMAN
        self.dpi = dpi or settings.OCR_DPI
        self.minimal_karakter = minimal_karakter if minimal_karakter is not None else settings.OCR_MIN_KARAKTER_TEKS_PDF

    def ekstrak(self, path, tipe_file, *, paksa_ocr=False):
        if tipe_file == TIPE_PDF:
            return self._ekstrak_pdf(path, paksa_ocr=paksa_ocr)
        if tipe_file in (TIPE_JPEG, TIPE_PNG):
            return self._ocr_gambar_file(path)
        raise EkstraksiGagal(f"Tipe file tidak didukung untuk ekstraksi: {tipe_file}")

    def _ekstrak_pdf(self, path, *, paksa_ocr=False):
        if not paksa_ocr:
            teks, jumlah = self.pdf_text_layer.ekstrak(path, self.maks_halaman)
            if teks_usable(teks, self.minimal_karakter):
                return HasilMentah(teks, METODE_TEXT_LAYER_PDF, self.pdf_text_layer.label(), None, jumlah)

        # PDF hasil scan (image-only), text layer tidak usable, atau dipaksa admin: OCR lokal per halaman.
        label = self.engine_ocr.periksa()
        halaman = render_halaman_pdf(path, dpi=self.dpi, maks_halaman=self.maks_halaman)
        hasil = [self.engine_ocr.baca_gambar(gambar) for gambar in halaman]  # satu halaman di memori sekaligus
        return HasilMentah(
            "\n\n".join(h.teks for h in hasil).strip(),
            METODE_OCR_LOKAL,
            f"{label} + pypdfium2",
            _rata_rata(h.confidence for h in hasil),
            len(hasil),
        )

    def _ocr_gambar_file(self, path):
        from PIL import Image, ImageOps

        label = self.engine_ocr.periksa()
        try:
            with Image.open(path) as asli:
                gambar = ImageOps.exif_transpose(asli).convert("RGB")
        except (OSError, Image.DecompressionBombError) as exc:
            raise EkstraksiGagal(f"Gambar tidak dapat dibuka ({type(exc).__name__}).") from exc
        hasil = self.engine_ocr.baca_gambar(gambar)
        return HasilMentah(hasil.teks, METODE_OCR_LOKAL, label, hasil.confidence, 1)
