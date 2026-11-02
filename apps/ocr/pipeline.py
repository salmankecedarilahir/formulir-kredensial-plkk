"""Pipeline ekstraksi lokal: file -> teks mentah.

    PDF   : text layer (pypdf) -> bila tidak usable (PDF hasil scan) -> render + OCR lokal
    JPEG/PNG : OCR lokal

Kelas `EkstraktorLokal` adalah adapter default yang dipakai layer dokumen
(`settings.OCR_EKSTRAKTOR`). Antarmukanya cukup satu method
`ekstrak(path, tipe_file, *, paksa_ocr=False) -> HasilMentah`, sehingga test memakai
ekstraktor palsu dan engine lain (tetap lokal) dapat ditambahkan tanpa mengubah
business logic. `paksa_ocr=True` melewati text layer PDF (dipilih admin untuk PDF
scan yang hanya memiliki sedikit teks digital, mis. catatan tanda tangan elektronik).

Engine OCR dipilih `settings.OCR_ENGINE`: "tesseract-cli" (program tesseract lokal) atau
"tesserocr" (library Tesseract di dalam proses; dipakai di Vercel). `OCR_BATAS_WAKTU_TOTAL_DETIK`
membatasi lama OCR satu dokumen agar request selesai sebelum batas durasi fungsi server: bila
tercapai setelah sebagian halaman terbaca, hasil berisi halaman yang sudah terbaca beserta
catatan eksplisit; bila belum ada halaman yang terbaca, ekstraksi gagal dengan pesan jelas.
Sebelum OCR, setiap halaman dirapikan (`OCR_PRAPROSES`, lihat praproses.py): kemiringan kecil diluruskan dan garis
tabel dihapus agar isi sel tabel (mis. daftar hadir) tidak hilang.
"""

import time
from dataclasses import dataclass

from django.conf import settings

from .engines import EkstraksiGagal, OcrDinonaktifkan, PdfTextLayer, TesseractCli, TesseractLib, render_halaman_pdf
from .praproses import perkiraan_dpi, rapikan_untuk_ocr

# Nilai yang sama dengan pilihan di apps.documents.models (dicek oleh test).
TIPE_PDF, TIPE_JPEG, TIPE_PNG = "PDF", "JPEG", "PNG"
METODE_TEXT_LAYER_PDF = "TEXT_LAYER_PDF"
METODE_OCR_LOKAL = "OCR_LOKAL"

ENGINE_TESSERACT_CLI = "tesseract-cli"
ENGINE_TESSEROCR = "tesserocr"


@dataclass(frozen=True)
class HasilMentah:
    teks: str
    metode: str
    engine: str
    confidence: float | None = None
    jumlah_halaman: int | None = None
    catatan: str = ""  # mis. hanya sebagian halaman terbaca karena batas waktu (tanpa isi dokumen)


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


def buat_engine_ocr():
    """Engine OCR sesuai settings. OCR_DINONAKTIFKAN selalu menang: tidak ada engine yang dijalankan."""
    if getattr(settings, "OCR_DINONAKTIFKAN", False):
        return OcrDinonaktifkan()  # mode demo: Tesseract tidak dijalankan sama sekali
    if settings.OCR_ENGINE == ENGINE_TESSEROCR:
        return TesseractLib(
            tessdata=settings.OCR_TESSDATA_DIR,
            bahasa=settings.OCR_TESSERACT_BAHASA,
            timeout_detik=settings.OCR_TIMEOUT_DETIK,
        )
    return TesseractCli(
        perintah=settings.OCR_TESSERACT_CMD,
        bahasa=settings.OCR_TESSERACT_BAHASA,
        timeout_detik=settings.OCR_TIMEOUT_DETIK,
    )


class EkstraktorLokal:
    def __init__(
        self,
        engine_ocr=None,
        pdf_text_layer=None,
        *,
        maks_halaman=None,
        dpi=None,
        minimal_karakter=None,
        batas_waktu_total=None,
        praproses=None,
    ):
        self.engine_ocr = engine_ocr or buat_engine_ocr()
        self.pdf_text_layer = pdf_text_layer or PdfTextLayer()
        self.maks_halaman = maks_halaman or settings.OCR_MAKS_HALAMAN
        self.dpi = dpi or settings.OCR_DPI
        self.minimal_karakter = minimal_karakter if minimal_karakter is not None else settings.OCR_MIN_KARAKTER_TEKS_PDF
        # 0/None = tanpa batas total (localhost); di Vercel diisi agar request tidak melewati maxDuration fungsi.
        self.batas_waktu_total = (
            batas_waktu_total if batas_waktu_total is not None else getattr(settings, "OCR_BATAS_WAKTU_TOTAL_DETIK", 0)
        )
        self.praproses = praproses if praproses is not None else getattr(settings, "OCR_PRAPROSES", True)
        self._tenggat = None

    def ekstrak(self, path, tipe_file, *, paksa_ocr=False):
        self._tenggat = time.monotonic() + self.batas_waktu_total if self.batas_waktu_total else None
        if tipe_file == TIPE_PDF:
            return self._ekstrak_pdf(path, paksa_ocr=paksa_ocr)
        if tipe_file in (TIPE_JPEG, TIPE_PNG):
            return self._ocr_gambar_file(path)
        raise EkstraksiGagal(f"Tipe file tidak didukung untuk ekstraksi: {tipe_file}")

    def _sisa_waktu(self):
        return None if self._tenggat is None else self._tenggat - time.monotonic()

    def _pesan_batas_waktu(self):
        return (
            f"OCR melebihi batas waktu server ({self.batas_waktu_total:g} detik) sebelum satu halaman pun selesai "
            "dibaca. Coba unggah ulang dengan halaman lebih sedikit atau resolusi lebih kecil, atau isi data secara "
            "manual dari dokumen asli."
        )

    def _baca(self, gambar, dpi):
        """OCR satu halaman; sisa batas waktu total (bila ada) diteruskan sebagai batas halaman."""
        if self.praproses:
            gambar = rapikan_untuk_ocr(gambar, dpi=dpi)
        sisa = self._sisa_waktu()
        if sisa is None:
            return self.engine_ocr.baca_gambar(gambar)
        return self.engine_ocr.baca_gambar(gambar, timeout_detik=sisa)

    def _ekstrak_pdf(self, path, *, paksa_ocr=False):
        if not paksa_ocr:
            teks, jumlah = self.pdf_text_layer.ekstrak(path, self.maks_halaman)
            if teks_usable(teks, self.minimal_karakter):
                return HasilMentah(teks, METODE_TEXT_LAYER_PDF, self.pdf_text_layer.label(), None, jumlah)

        # PDF hasil scan (image-only), text layer tidak usable, atau dipaksa admin: OCR lokal per halaman.
        label = self.engine_ocr.periksa()
        halaman = render_halaman_pdf(path, dpi=self.dpi, maks_halaman=self.maks_halaman)
        hasil, terpotong, catatan = [], False, ""
        try:
            for gambar in halaman:  # satu halaman di memori sekaligus
                sisa = self._sisa_waktu()
                if sisa is not None and sisa <= 1:
                    terpotong = True
                    break
                try:
                    hasil.append(self._baca(gambar, self.dpi))
                except EkstraksiGagal:
                    sisa = self._sisa_waktu()
                    if sisa is None or sisa > 1:
                        raise  # gagal karena sebab lain, bukan batas waktu total
                    terpotong = True
                    break
        finally:
            halaman.close()  # generator: dokumen PDF tetap ditutup walau berhenti lebih awal
        if terpotong:
            if not hasil:
                raise EkstraksiGagal(self._pesan_batas_waktu())
            catatan = (
                f"Batas waktu OCR server ({self.batas_waktu_total:g} detik) tercapai: hanya {len(hasil)} halaman "
                "pertama yang dibaca. Halaman berikutnya belum terbaca; periksa secara manual dari dokumen asli."
            )
        return HasilMentah(
            "\n\n".join(h.teks for h in hasil).strip(),
            METODE_OCR_LOKAL,
            f"{label} + pypdfium2",
            _rata_rata(h.confidence for h in hasil),
            len(hasil),
            catatan,
        )

    def _ocr_gambar_file(self, path):
        from PIL import Image, ImageOps

        label = self.engine_ocr.periksa()
        try:
            with Image.open(path) as asli:
                gambar = ImageOps.exif_transpose(asli).convert("RGB")
        except (OSError, Image.DecompressionBombError) as exc:
            raise EkstraksiGagal(f"Gambar tidak dapat dibuka ({type(exc).__name__}).") from exc
        sisa = self._sisa_waktu()
        if sisa is not None and sisa <= 1:
            raise EkstraksiGagal(self._pesan_batas_waktu())
        try:
            hasil = self._baca(gambar, perkiraan_dpi(gambar))
        except EkstraksiGagal as exc:
            sisa = self._sisa_waktu()
            if sisa is not None and sisa <= 1:
                raise EkstraksiGagal(self._pesan_batas_waktu()) from exc
            raise
        return HasilMentah(hasil.teks, METODE_OCR_LOKAL, label, hasil.confidence, 1)
