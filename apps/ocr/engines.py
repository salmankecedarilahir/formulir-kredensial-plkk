"""Engine ekstraksi teks LOKAL (tanpa layanan cloud / API pihak ketiga).

Modul ini tidak mengenal kredensial, dokumen, maupun database: hanya
"file/gambar -> teks". Seluruh pemrosesan berjalan di komputer ini:

- PdfTextLayer : mengambil teks digital dari PDF (pypdf), tanpa OCR.
- TesseractCli : OCR gambar memakai program Tesseract yang terpasang lokal,
                 dipanggil langsung lewat subprocess (dengan timeout).
- TesseractLib : OCR gambar memakai library Tesseract DI DALAM proses Python (paket
                 tesserocr) + data bahasa yang ikut di-deploy; untuk server tanpa
                 program tesseract (Vercel). Hasil disusun dari TSV yang sama.
- render_halaman_pdf : merender halaman PDF hasil scan menjadi gambar (pypdfium2)
                 agar dapat di-OCR.

Bila program/dependency belum terpasang, engine melempar `EngineTidakTersedia`
berisi petunjuk setup; pemanggil wajib menangkapnya (gagal dengan rapi).
Teks dokumen tidak pernah ditulis ke log maupun ke pesan exception.
"""

import importlib.metadata
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

PESAN_SETUP_TESSERACT = (
    "Tesseract OCR belum terpasang atau tidak ditemukan. Pasang Tesseract (beserta data bahasa "
    "Indonesia 'ind') di komputer ini, lalu pastikan perintah 'tesseract' ada di PATH atau isi "
    "OCR_TESSERACT_CMD di file .env dengan path lengkapnya. Lihat README bagian OCR."
)

PESAN_SETUP_TESSEROCR = (
    "Paket tesserocr (library Tesseract untuk Python) belum terpasang di server. Pasang dependency dari "
    "requirements.txt (wheel Linux), atau pakai OCR_ENGINE=tesseract-cli dengan program Tesseract lokal."
)

PESAN_TESSEROCR_THREAD = (
    "Library tesserocr tidak dapat dimuat di thread ini (harus dimuat saat aplikasi start). Muat ulang halaman; bila "
    "berulang, hubungi pengelola aplikasi."
)

# Kepala kolom TSV Tesseract. Program tesseract menulisnya sendiri; API library (GetTSVText) tidak.
KEPALA_TSV = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


PESAN_OCR_DINONAKTIFKAN = (
    "OCR otomatis tidak tersedia pada deployment demo ini. Lakukan verifikasi/input data secara manual "
    "dari dokumen asli. (PDF digital dengan text layer tetap dapat dibaca otomatis.)"
)


class EngineTidakTersedia(Exception):
    """Engine/dependency lokal belum terpasang. Pesan berisi petunjuk setup (tanpa isi dokumen)."""


class EkstraksiGagal(Exception):
    """Engine tersedia tetapi gagal memproses file (rusak, terenkripsi, timeout, ...)."""


@dataclass(frozen=True)
class HasilOcrGambar:
    teks: str
    confidence: float | None  # rata-rata confidence kata (0-100) bila engine menyediakannya


def versi_paket(nama):
    try:
        return importlib.metadata.version(nama)
    except importlib.metadata.PackageNotFoundError:
        return "?"


# ---------------------------------------------------------------------------
# PDF digital: text layer
# ---------------------------------------------------------------------------


class PdfTextLayer:
    """Ambil teks yang sudah tertanam di PDF digital (bukan scan)."""

    def label(self):
        return f"pypdf {versi_paket('pypdf')}"

    def ekstrak(self, path, maks_halaman):
        """Kembalikan (teks, jumlah_halaman_dibaca). PDF tanpa text layer menghasilkan teks kosong."""
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                # PDF yang hanya diproteksi izin cetak/salin dapat dibuka dengan password kosong.
                try:
                    if not reader.decrypt(""):
                        raise EkstraksiGagal("PDF terenkripsi (perlu password); isi data dokumen secara manual.")
                except NotImplementedError as exc:  # algoritma enkripsi butuh paket kriptografi tambahan
                    raise EkstraksiGagal("PDF terenkripsi dengan algoritma yang tidak didukung.") from exc
            halaman = reader.pages[:maks_halaman]
            teks = "\n\n".join((page.extract_text() or "").strip() for page in halaman)
        except EkstraksiGagal:
            raise
        except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
            raise EkstraksiGagal(f"PDF tidak dapat dibaca ({type(exc).__name__}).") from exc
        return teks.strip(), len(halaman)


# ---------------------------------------------------------------------------
# OCR gambar: Tesseract lokal
# ---------------------------------------------------------------------------


class TesseractCli:
    """Adapter OCR untuk program Tesseract lokal.

    Dipanggil langsung lewat subprocess (bukan lewat layanan apa pun). Gambar
    ditulis sementara ke folder temporary yang langsung dihapus setelah OCR.
    """

    nama = "tesseract"

    def __init__(self, perintah="", bahasa="ind+eng", timeout_detik=60, psm=3):
        self.perintah = perintah or ""
        self.bahasa = bahasa or "ind+eng"
        self.timeout_detik = timeout_detik
        self.psm = psm

    def _cmd(self):
        if self.perintah:
            path = Path(self.perintah)
            if path.is_file():
                return str(path)
            ditemukan = shutil.which(self.perintah)
            if ditemukan:
                return ditemukan
            raise EngineTidakTersedia(
                f"OCR_TESSERACT_CMD menunjuk ke program yang tidak ditemukan: {self.perintah}. {PESAN_SETUP_TESSERACT}"
            )
        ditemukan = shutil.which("tesseract")
        if not ditemukan:
            raise EngineTidakTersedia(PESAN_SETUP_TESSERACT)
        return ditemukan

    def _jalankan(self, args, timeout):
        try:
            return subprocess.run(args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False)
        except FileNotFoundError as exc:
            raise EngineTidakTersedia(PESAN_SETUP_TESSERACT) from exc
        except subprocess.TimeoutExpired as exc:
            raise EkstraksiGagal(f"OCR melebihi batas waktu {timeout} detik.") from exc
        except OSError as exc:
            raise EngineTidakTersedia(f"Tesseract tidak dapat dijalankan ({type(exc).__name__}).") from exc

    def periksa(self):
        """Pastikan Tesseract dan data bahasanya tersedia. Kembalikan label engine (nama + versi + bahasa)."""
        cmd = self._cmd()
        versi = self._jalankan([cmd, "--version"], timeout=20)
        if versi.returncode != 0:
            raise EngineTidakTersedia(f"Tesseract tidak dapat dijalankan (kode keluar {versi.returncode}).")
        keluaran = (versi.stdout or versi.stderr).decode("utf-8", errors="replace")
        cocok = re.search(r"tesseract\s+v?([\w.\-]+)", keluaran, re.IGNORECASE)
        label_versi = cocok.group(1) if cocok else "?"

        daftar = self._jalankan([cmd, "--list-langs"], timeout=20)
        bahasa_terpasang = {
            baris.strip()
            for baris in (daftar.stdout + daftar.stderr).decode("utf-8", errors="replace").splitlines()
            if baris.strip() and not baris.lower().startswith("list of")
        }
        kurang = [b for b in self.bahasa.split("+") if b and b not in bahasa_terpasang]
        if kurang:
            raise EngineTidakTersedia(
                f"Data bahasa Tesseract belum terpasang: {', '.join(kurang)}. Pasang file "
                f"<bahasa>.traineddata ke folder tessdata, atau ubah OCR_TESSERACT_BAHASA di .env."
            )
        return f"tesseract {label_versi} ({self.bahasa})"

    def baca_gambar(self, gambar, *, timeout_detik=None):
        """OCR satu gambar. `timeout_detik` (opsional) memperketat batas per halaman, mis. sisa batas waktu total."""
        cmd = self._cmd()
        batas = batas_halaman(self.timeout_detik, timeout_detik)
        with tempfile.TemporaryDirectory(prefix="plkk-ocr-") as tmp:
            path = Path(tmp) / "halaman.png"
            gambar.save(path, format="PNG")
            hasil = self._jalankan(
                [cmd, str(path), "stdout", "-l", self.bahasa, "--psm", str(self.psm), "tsv"],
                timeout=batas,
            )
        if hasil.returncode != 0:
            # stderr tidak disertakan: cukup kode keluar, tanpa isi dokumen.
            raise EkstraksiGagal(f"Tesseract gagal memproses gambar (kode keluar {hasil.returncode}).")
        return baca_tsv_tesseract(hasil.stdout.decode("utf-8", errors="replace"))


def batas_halaman(timeout_engine, timeout_diminta):
    """Batas waktu OCR satu halaman (detik): batas engine, diperketat oleh `timeout_diminta` bila ada (minimal 1)."""
    if timeout_diminta is None:
        return timeout_engine
    return max(1, min(timeout_engine, timeout_diminta))


def muat_tesserocr():
    """Impor paket tesserocr. Harus pertama kali dipanggil dari thread utama (lihat OcrConfig.ready)."""
    try:
        import tesserocr
    except ImportError as exc:
        raise EngineTidakTersedia(PESAN_SETUP_TESSEROCR) from exc
    except ValueError as exc:  # "signal only works in main thread": diimpor pertama kali dari thread request
        raise EngineTidakTersedia(PESAN_TESSEROCR_THREAD) from exc
    return tesserocr


class TesseractLib:
    """Adapter OCR memakai library Tesseract di dalam proses Python (paket tesserocr).

    Untuk server yang tidak menyediakan program `tesseract` (mis. Vercel): wheel Linux tesserocr sudah membawa
    libtesseract + leptonica, sedangkan data bahasa (*.traineddata) dibaca dari folder `tessdata` yang ikut
    di-deploy (apps/ocr/tessdata). Tidak ada subprocess, file sementara, maupun layanan luar: gambar diserahkan
    langsung dari memori. Teks disusun dari TSV Tesseract dengan `baca_tsv_tesseract`, sama seperti TesseractCli,
    sehingga parser menerima format teks yang sama.
    """

    nama = "tesserocr"

    def __init__(self, tessdata="", bahasa="ind+eng", timeout_detik=60, psm=3):
        self.tessdata = Path(tessdata) if tessdata else None
        self.bahasa = bahasa or "ind+eng"
        self.timeout_detik = timeout_detik
        self.psm = psm

    @staticmethod
    def _modul():
        return muat_tesserocr()

    def periksa(self):
        """Pastikan tesserocr dan data bahasanya tersedia. Kembalikan label engine (versi + bahasa)."""
        tesserocr = self._modul()
        if self.tessdata is None or not self.tessdata.is_dir():
            raise EngineTidakTersedia("Folder data bahasa Tesseract (OCR_TESSDATA_DIR) tidak ditemukan di server.")
        kurang = [b for b in self.bahasa.split("+") if b and not (self.tessdata / f"{b}.traineddata").is_file()]
        if kurang:
            raise EngineTidakTersedia(
                f"Data bahasa Tesseract belum tersedia di server: {', '.join(kurang)}. Pastikan file "
                f"<bahasa>.traineddata ada di folder OCR_TESSDATA_DIR dan ikut di-deploy."
            )
        cocok = re.search(r"tesseract\s+v?([\w.\-]+)", tesserocr.tesseract_version(), re.IGNORECASE)
        label_versi = cocok.group(1) if cocok else "?"
        return f"tesseract {label_versi} ({self.bahasa}) via tesserocr {versi_paket('tesserocr')}"

    def baca_gambar(self, gambar, *, timeout_detik=None):
        """OCR satu gambar PIL. `timeout_detik` (opsional) memperketat batas per halaman."""
        tesserocr = self._modul()
        batas = batas_halaman(self.timeout_detik, timeout_detik)
        mulai = time.monotonic()
        try:
            # Satu instance API per gambar: aman untuk request serempak (instance tidak dibagi antar-thread).
            with tesserocr.PyTessBaseAPI(path=f"{self.tessdata}{os.sep}", lang=self.bahasa, psm=self.psm) as api:
                api.SetImage(gambar)
                if not api.Recognize(timeout=int(batas * 1000)):
                    if time.monotonic() - mulai >= batas * 0.9:
                        raise EkstraksiGagal(f"OCR melebihi batas waktu {batas:g} detik.")
                    raise EkstraksiGagal("Tesseract gagal memproses gambar.")
                tsv = api.GetTSVText(0)
        except RuntimeError as exc:  # gagal inisialisasi (data bahasa rusak/tidak cocok); pesan asli memuat path server
            raise EngineTidakTersedia("Library Tesseract tidak dapat dimuat dengan data bahasa di server.") from exc
        return baca_tsv_tesseract(f"{KEPALA_TSV}\n{tsv}")


def baca_tsv_tesseract(tsv):
    """Susun teks + rata-rata confidence dari keluaran TSV Tesseract.

    Kolom: level page_num block_num par_num line_num word_num left top width height conf text.
    Kata dikelompokkan per baris; paragraf/blok dipisah baris kosong.
    """
    baris_tsv = tsv.splitlines()
    if not baris_tsv:
        return HasilOcrGambar("", None)
    kepala = baris_tsv[0].split("\t")
    try:
        i_level, i_blok, i_par, i_baris = (kepala.index(k) for k in ("level", "block_num", "par_num", "line_num"))
        i_conf, i_teks = kepala.index("conf"), kepala.index("text")
    except ValueError:
        return HasilOcrGambar("", None)

    keluaran, kata_baris, conf = [], [], []
    kunci_baris = kunci_par = None
    for baris in baris_tsv[1:]:
        kolom = baris.split("\t")
        if len(kolom) <= i_teks or kolom[i_level] != "5":
            continue
        kata = kolom[i_teks].strip()
        if not kata:
            continue
        par = (kolom[i_blok], kolom[i_par])
        kunci = (*par, kolom[i_baris])
        if kunci != kunci_baris and kata_baris:
            keluaran.append(" ".join(kata_baris))
            kata_baris = []
            if par != kunci_par:
                keluaran.append("")
        kunci_baris, kunci_par = kunci, par
        kata_baris.append(kata)
        try:
            nilai = float(kolom[i_conf])
        except ValueError:
            continue
        if nilai >= 0:
            conf.append(nilai)
    if kata_baris:
        keluaran.append(" ".join(kata_baris))
    teks = "\n".join(keluaran).strip()
    return HasilOcrGambar(teks, round(sum(conf) / len(conf), 1) if conf else None)


# ---------------------------------------------------------------------------
# Render PDF scan menjadi gambar
# ---------------------------------------------------------------------------


def render_halaman_pdf(path, *, dpi, maks_halaman):
    """Render halaman PDF (maks. `maks_halaman`) menjadi gambar PIL memakai pypdfium2 (lokal).

    Generator: halaman dirender satu per satu agar memori tidak menampung semua halaman sekaligus.
    """
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise EngineTidakTersedia(
            "Paket pypdfium2 belum terpasang (dibutuhkan untuk OCR PDF hasil scan). "
            "Jalankan: pip install -r requirements.txt"
        ) from exc

    try:
        pdf = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        raise EkstraksiGagal("PDF tidak dapat dirender untuk OCR (rusak atau terenkripsi).") from exc
    try:
        for indeks in range(min(len(pdf), maks_halaman)):
            halaman = pdf[indeks]
            try:
                gambar = halaman.render(scale=dpi / 72).to_pil()
            finally:
                halaman.close()
            yield gambar
    finally:
        pdf.close()


class OcrDinonaktifkan:
    """Pengganti TesseractCli saat settings.OCR_DINONAKTIFKAN (mode demo, mis. Vercel tanpa Tesseract).

    Tidak pernah menjalankan program apa pun dan tidak pernah menghasilkan teks: setiap pemakaian gagal dengan
    EngineTidakTersedia berpesan eksplisit sehingga dokumen berstatus FAILED dan admin mengisi data manual
    (tidak ada OCR yang berpura-pura sukses). Teks digital PDF dibaca pypdf SEBELUM engine ini dipanggil.
    """

    def periksa(self):
        raise EngineTidakTersedia(PESAN_OCR_DINONAKTIFKAN)

    def baca_gambar(self, gambar, *, timeout_detik=None):
        raise EngineTidakTersedia(PESAN_OCR_DINONAKTIFKAN)
