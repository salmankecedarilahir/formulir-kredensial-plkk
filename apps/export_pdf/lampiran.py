"""Lampiran dokumen asli pada PDF export: Formulir resmi + Daftar Lampiran + seluruh dokumen asli kredensial.

    gabungkan(kredensial, hasil_formulir, versi=...) -> HasilGabungan

Susunan file: (A) seluruh halaman formulir resmi hasil overlay, TIDAK diubah; (B) halaman Daftar Lampiran; (C) dokumen
asli yang CURRENT milik kredensial ini, urut: 1. Surat Izin Operasional, 2. Daftar Dokter & SIP (Rekap SIP Dokter,
Daftar Dokter Aktif), 3. dokumen legalitas lain (SIP), 4. jenis lain; dalam satu kelompok urut waktu upload lalu ID.
Dokumen yang sudah DIGANTI (riwayat upload) tidak dilampirkan, tetapi jumlahnya disebut pada Daftar Lampiran.

- File asli hanya DIBACA dari storage (privat/Blob); tidak diubah. Isi dicocokkan dengan SHA-256 saat upload.
- PDF digabung apa adanya; JPG/PNG dijadikan satu halaman PDF (A4, proporsional, orientasi EXIF dihormati).
- Tidak ada OCR/ekstraksi ulang. Hanya dokumen milik kredensial ini (filter kredensial + is_current).
- Satu lampiran saja yang gagal (tidak ditemukan, rusak, terenkripsi, format tidak didukung, isi berubah) atau total
  ukuran melebihi batas -> LampiranGagal; export dibatalkan utuh (tidak ada lampiran yang dilewati diam-diam).
- Batas ukuran (EXPORT_PDF_UKURAN_MAKS_MB) menjaga memori dan batas respons unduhan Vercel Function (4,5 MB).
"""

import hashlib
import io
import re
from dataclasses import dataclass, field

from django.conf import settings

from apps.documents.models import JENIS_BUKTI_SERTIFIKASI, Dokumen, JenisDokumen, TipeFile

from . import overlay

KELOMPOK_JENIS = {
    JenisDokumen.IZIN_OPERASIONAL: 1,
    JenisDokumen.REKAP_SIP_DOKTER: 2,
    JenisDokumen.DAFTAR_DOKTER_AKTIF: 2,
    JenisDokumen.SIP: 3,
    JenisDokumen.NPWP: 4,
    JenisDokumen.BPJS_KETENAGAKERJAAN: 4,
    JenisDokumen.PANDUAN_PRAKTIK_KLINIS: 4,
    **{jenis: 5 for jenis in JENIS_BUKTI_SERTIFIKASI},
}
KELOMPOK_LAIN = 6

A4 = (595.2756, 841.8898)
MARGIN = 42
FONT, FONT_TEBAL = "Helvetica", "Helvetica-Bold"
# Tabel lampiran buatan sistem (Daftar Lampiran, Rekap SIP Dokter): teks panjang dibungkus, tidak dipotong.
UKURAN_ISI = 8.5
JARAK_BARIS = 10.5  # jarak antarbaris teks dalam satu sel
PADDING_BARIS = 4.5  # jarak antarbaris tabel
JARAK_SEL = 6  # jarak teks ke kolom berikutnya
TINGGI_JUDUL = 38  # judul + nama faskes/periode di atas tabel
CADANGAN_BAWAH = 24  # baris "Jumlah ..." dan kaki halaman
# Lebar kolom (total 511 pt = A4 dikurangi margin kiri-kanan).
KOLOM_DAFTAR = (("No", 24), ("Jenis dokumen", 172), ("Nama file", 205), ("Jumlah hal.", 56), ("Halaman", 54))
KOLOM_REKAP = (("No", 22), ("Nama dokter", 160), ("Jenis dokter", 128), ("Nomor SIP", 128), ("Berlaku sampai", 73))


class LampiranGagal(Exception):
    """Lampiran tidak dapat dibaca/digabung; pesan aman untuk admin (tanpa path storage internal)."""


class StorageSementaraGagal(LampiranGagal):
    """Storage gagal dibaca (bukan file hilang/rusak): dapat dicoba ulang. Tetap LampiranGagal bagi export resmi."""


@dataclass
class Lampiran:
    dokumen: Dokumen
    reader: object
    jumlah_halaman: int
    halaman_awal: int = 0

    @property
    def halaman_akhir(self):
        return self.halaman_awal + self.jumlah_halaman - 1


@dataclass
class HasilGabungan:
    data: bytes
    halaman_formulir: int
    halaman_daftar: int
    jumlah_halaman_total: int
    lampiran: list = field(default_factory=list)
    tidak_dilampirkan: int = 0

    def snapshot(self):
        """Metadata lampiran untuk ExportPDF.snapshot["lampiran"] (bukti isi file export saat itu)."""
        return {
            "halaman_formulir": self.halaman_formulir,
            "halaman_daftar_lampiran": self.halaman_daftar,
            "jumlah_halaman_total": self.jumlah_halaman_total,
            "dokumen_diganti_tidak_dilampirkan": self.tidak_dilampirkan,
            "dokumen": [
                {
                    "nomor": nomor,
                    "dokumen_id": item.dokumen.pk,
                    "jenis": item.dokumen.jenis,
                    "jenis_label": item.dokumen.get_jenis_display(),
                    "nama_file_asli": item.dokumen.nama_file_asli,
                    "tipe_file": item.dokumen.tipe_file,
                    "sha256": item.dokumen.sha256,
                    "jumlah_halaman": item.jumlah_halaman,
                    "halaman_awal": item.halaman_awal,
                    "halaman_akhir": item.halaman_akhir,
                }
                for nomor, item in enumerate(self.lampiran, start=1)
            ],
        }


def batas_byte():
    return int(float(settings.EXPORT_PDF_UKURAN_MAKS_MB) * 1024 * 1024)


def dokumen_lampiran(kredensial):
    """Dokumen CURRENT milik kredensial ini dalam urutan lampiran yang deterministik.

    File Excel rekap tidak digabung (bukan PDF/gambar); isinya tercetak pada tabel Rekap SIP Dokter (rekap_tabel).
    """
    daftar = list(Dokumen.objects.filter(kredensial=kredensial, is_current=True).exclude(tipe_file=TipeFile.XLSX))
    return sorted(daftar, key=lambda d: (KELOMPOK_JENIS.get(d.jenis, KELOMPOK_LAIN), d.diupload_pada, d.pk))


@dataclass
class TabelRekapSIP:
    """Lampiran buatan sistem: tabel Rekap SIP Dokter dari baris rekap (pengganti "dokumen" pada daftar lampiran)."""

    data: bytes
    pk: None = None
    jenis: str = "REKAP_SIP_TABEL"
    tipe_file: str = TipeFile.PDF
    nama_file_asli: str = "Tabel Rekap SIP Dokter"

    @property
    def sha256(self):
        return hashlib.sha256(self.data).hexdigest()

    @property
    def ukuran_byte(self):
        return len(self.data)

    def get_jenis_display(self):
        return "Rekap SIP Dokter"


def rekap_tabel(kredensial):
    """Lampiran tabel Rekap SIP Dokter (nama, jenis dokter, nomor SIP, berlaku sampai), atau None bila tidak ada baris."""
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas

    from apps.sdm.models import DokterRekapSIP

    baris = list(DokterRekapSIP.objects.filter(kredensial=kredensial).order_by("pk"))
    if not baris:
        return None
    isi = [
        [str(nomor), b.nama or "-", b.label_jenis or "-", b.nomor_sip or "-",
         b.berlaku_sampai.strftime("%d-%m-%Y") if b.berlaku_sampai else "-"]
        for nomor, b in enumerate(baris, start=1)
    ]
    halaman = _bagi_halaman(KOLOM_REKAP, isi)
    keluaran = io.BytesIO()
    c = canvas.Canvas(keluaran, pagesize=A4, pageCompression=1)
    for indeks, isi_halaman in enumerate(halaman):
        _gambar_tabel(c, "REKAP SIP DOKTER", f"{kredensial.nama_faskes_snapshot} - Periode {kredensial.periode}",
                      KOLOM_REKAP, isi_halaman, penutup=f"Jumlah dokter: {len(baris)}." if indeks == len(halaman) - 1 else "",
                      kaki=f"Rekap SIP Dokter - halaman {indeks + 1} dari {len(halaman)}" if len(halaman) > 1 else "")
        c.showPage()
    c.save()
    data = keluaran.getvalue()
    return Lampiran(dokumen=TabelRekapSIP(data), reader=PdfReader(io.BytesIO(data)), jumlah_halaman=len(halaman))


def _nama(dokumen):
    return f"\"{dokumen.nama_file_asli}\" ({dokumen.get_jenis_display()})"


def _baca(dokumen):
    if not dokumen.file:
        raise LampiranGagal(f"File lampiran {_nama(dokumen)} tidak tercatat di storage.")
    try:
        with dokumen.file.storage.open(dokumen.file.name, "rb") as berkas:
            data = berkas.read()
    except FileNotFoundError:
        raise LampiranGagal(f"File lampiran {_nama(dokumen)} tidak ditemukan di storage.") from None
    except OSError:
        raise StorageSementaraGagal(f"File lampiran {_nama(dokumen)} tidak dapat dibaca dari storage. Coba lagi nanti.") from None
    if hashlib.sha256(data).hexdigest() != dokumen.sha256:
        raise LampiranGagal(f"Isi file lampiran {_nama(dokumen)} berbeda dari saat diupload (SHA-256 tidak cocok).")
    return data


def _baca_pdf(data, dokumen):
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise LampiranGagal(f"Lampiran {_nama(dokumen)} terenkripsi/berpassword sehingga tidak dapat digabung.")
        jumlah = len(reader.pages)
        for halaman in reader.pages:
            halaman.mediabox  # noqa: B018 - memastikan struktur halaman terbaca
    except LampiranGagal:
        raise
    except Exception:  # noqa: BLE001 - pypdf melempar berbagai galat untuk file rusak
        raise LampiranGagal(f"Lampiran {_nama(dokumen)} rusak atau bukan PDF yang dapat dibaca.") from None
    if jumlah < 1:
        raise LampiranGagal(f"Lampiran {_nama(dokumen)} tidak memiliki halaman.")
    return reader


def _gambar_ke_pdf(data, dokumen):
    """Satu gambar -> satu halaman PDF A4 (lanskap bila gambar melebar). File asli tidak diubah."""
    from PIL import Image, ImageOps
    from pypdf import PdfReader
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    try:
        gambar = Image.open(io.BytesIO(data))
        gambar.load()
        orientasi = gambar.getexif().get(0x0112, 1)
        if orientasi not in (None, 1):
            gambar = ImageOps.exif_transpose(gambar)
            if gambar.mode not in ("RGB", "L"):
                gambar = gambar.convert("RGB")
            ulang = io.BytesIO()
            gambar.save(ulang, "PNG")
            sumber = ulang.getvalue()
        else:
            sumber = data
        lebar, tinggi = gambar.size
    except Exception:  # noqa: BLE001 - Pillow melempar berbagai galat untuk gambar rusak
        raise LampiranGagal(f"Lampiran {_nama(dokumen)} adalah gambar yang rusak atau tidak dapat dibaca.") from None
    if lebar < 1 or tinggi < 1:
        raise LampiranGagal(f"Lampiran {_nama(dokumen)} adalah gambar kosong.")

    halaman = (A4[1], A4[0]) if lebar > tinggi else A4
    skala = min((halaman[0] - 2 * 24) / lebar, (halaman[1] - 2 * 24) / tinggi)
    w, h = lebar * skala, tinggi * skala
    keluaran = io.BytesIO()
    c = canvas.Canvas(keluaran, pagesize=halaman, pageCompression=1)
    c.setTitle(dokumen.nama_file_asli)
    c.drawImage(ImageReader(io.BytesIO(sumber)), (halaman[0] - w) / 2, (halaman[1] - h) / 2, width=w, height=h, mask="auto")
    c.showPage()
    c.save()
    return PdfReader(io.BytesIO(keluaran.getvalue()))


def _muat(dokumen):
    data = _baca(dokumen)
    if dokumen.tipe_file == TipeFile.PDF:
        reader = _baca_pdf(data, dokumen)
    elif dokumen.tipe_file in (TipeFile.JPEG, TipeFile.PNG):
        reader = _gambar_ke_pdf(data, dokumen)
    else:
        raise LampiranGagal(f"Format lampiran {_nama(dokumen)} ({dokumen.tipe_file}) tidak didukung untuk digabung.")
    return Lampiran(dokumen=dokumen, reader=reader, jumlah_halaman=len(reader.pages))


def _teks(teks, font, ukuran, lebar):
    teks, _ = overlay.bersihkan_teks(teks)
    return overlay.muat_satu_baris(teks, font, ukuran, ukuran, lebar)[1]


def _bungkus(teks, font, ukuran, lebar):
    """Baris teks satu sel tabel: dibungkus per kata, tidak dipotong. Kata panjang tanpa spasi (mis. nomor SIP
    "446/0101/SIP/DINKES/2024") dipecah setelah "/" atau "-", baru per karakter bila masih terlalu panjang."""
    teks, _ = overlay.bersihkan_teks(teks)
    baris, sekarang = [], ""
    for kata in teks.split(" "):
        for i, bagian in enumerate(re.findall(r"[^/-]+[/-]?|[/-]", kata) or [""]):
            sambung = (" " if sekarang and i == 0 else "") + bagian
            if overlay.lebar_teks(sekarang + sambung, font, ukuran) <= lebar:
                sekarang += sambung
                continue
            if sekarang:
                baris.append(sekarang)
            pecahan = overlay._bungkus(bagian, font, ukuran, lebar) or [""]
            baris.extend(pecahan[:-1])
            sekarang = pecahan[-1]
    if sekarang:
        baris.append(sekarang)
    return baris or [""]


def _baris_tabel(kolom, nilai, font=FONT, ukuran=UKURAN_ISI):
    """(baris teks per sel, tinggi baris) untuk satu baris tabel."""
    sel = [_bungkus(teks, font, ukuran, lebar - JARAK_SEL) for (_, lebar), teks in zip(kolom, nilai)]
    return sel, max(len(s) for s in sel) * JARAK_BARIS + PADDING_BARIS


def _bagi_halaman(kolom, isi):
    """Baris tabel dibagi ke halaman A4 menurut tinggi sebenarnya (baris yang dibungkus lebih tinggi). Minimal satu
    halaman (tabel kosong)."""
    _, tinggi_kepala = _baris_tabel(kolom, [judul for judul, _ in kolom], FONT_TEBAL)
    tersedia = A4[1] - 2 * MARGIN - TINGGI_JUDUL - tinggi_kepala - CADANGAN_BAWAH
    halaman, sekarang, terpakai = [], [], 0
    for nilai in isi:
        sel, tinggi = _baris_tabel(kolom, nilai)
        if sekarang and terpakai + tinggi > tersedia:
            halaman.append(sekarang)
            sekarang, terpakai = [], 0
        sekarang.append((sel, tinggi))
        terpakai += tinggi
    halaman.append(sekarang)
    return halaman


def _gambar_tabel(c, judul, sub, kolom, isi_halaman, *, kosong="", penutup="", kaki=""):
    """Satu halaman tabel lampiran (judul, nama faskes - periode, kepala kolom, baris yang sudah dibagi)."""
    lebar, tinggi = A4
    y = tinggi - MARGIN
    c.setFont(FONT_TEBAL, 14)
    c.drawString(MARGIN, y, judul)
    y -= 16
    c.setFont(FONT, 9)
    c.drawString(MARGIN, y, _teks(sub, FONT, 9, lebar - 2 * MARGIN))
    y -= 22
    sel_kepala, _ = _baris_tabel(kolom, [j for j, _ in kolom], FONT_TEBAL)
    y = _gambar_baris(c, y, kolom, sel_kepala, FONT_TEBAL) + JARAK_BARIS + PADDING_BARIS - 5  # 5 pt di bawah baris kepala terakhir
    c.line(MARGIN, y, lebar - MARGIN, y)
    y -= 13
    if not isi_halaman and kosong:
        c.setFont(FONT, UKURAN_ISI)
        c.drawString(MARGIN, y, kosong)
        y -= JARAK_BARIS + PADDING_BARIS
    for sel, _ in isi_halaman:
        y = _gambar_baris(c, y, kolom, sel, FONT)
    if penutup:
        c.setFont(FONT, 8.5)
        c.drawString(MARGIN, y - 6, penutup)
    if kaki:
        c.setFont(FONT, 8)
        c.drawString(MARGIN, MARGIN / 2, kaki)


def _gambar_baris(c, y, kolom, sel, font):
    """Gambar satu baris tabel (sel boleh beberapa baris teks); mengembalikan y baris berikutnya."""
    c.setFont(font, UKURAN_ISI)
    x = MARGIN
    for (_, lebar_kolom), teks in zip(kolom, sel):
        for i, potong in enumerate(teks):
            c.drawString(x, y - i * JARAK_BARIS, potong)
        x += lebar_kolom
    return y - max(len(t) for t in sel) * JARAK_BARIS - PADDING_BARIS


def _isi_daftar(lampiran):
    return [
        [str(nomor), item.dokumen.get_jenis_display(), item.dokumen.nama_file_asli, str(item.jumlah_halaman),
         f"{item.halaman_awal}" if item.jumlah_halaman == 1 else f"{item.halaman_awal}-{item.halaman_akhir}"]
        for nomor, item in enumerate(lampiran, start=1)
    ]


def _halaman_daftar(kredensial, versi, lampiran, tidak_dilampirkan, jumlah_halaman_daftar):
    """Halaman Daftar Lampiran (reportlab, font standar PDF). Menyebut halaman tiap lampiran di file gabungan."""
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas

    keluaran = io.BytesIO()
    c = canvas.Canvas(keluaran, pagesize=A4, pageCompression=1)
    halaman = _bagi_halaman(KOLOM_DAFTAR, _isi_daftar(lampiran))
    for indeks, isi_halaman in enumerate(halaman):
        _gambar_tabel(c, "DAFTAR LAMPIRAN", f"{kredensial.nama_faskes_snapshot} - Periode {kredensial.periode}",
                      KOLOM_DAFTAR, isi_halaman, kosong="Tidak ada dokumen lampiran.",
                      penutup=f"Jumlah lampiran: {len(lampiran)} dokumen." if indeks == len(halaman) - 1 else "",
                      kaki=f"Daftar Lampiran - halaman {indeks + 1} dari {jumlah_halaman_daftar}" if jumlah_halaman_daftar > 1 else "")
        c.showPage()
    c.save()
    return PdfReader(io.BytesIO(keluaran.getvalue()))


def _hapus_outline_null(writer):
    """Template resmi menyimpan /Outlines = null; bookmark baru butuh dictionary. Hanya salinan di writer yang diubah."""
    from pypdf.generic import NameObject, NullObject

    try:
        outline = writer.root_object["/Outlines"]
    except KeyError:
        return
    if isinstance(outline, NullObject):
        del writer.root_object[NameObject("/Outlines")]


def gabungkan(kredensial, hasil_formulir, *, versi, batas=None):
    """PDF formulir resmi (overlay.HasilPDF) + Daftar Lampiran + dokumen asli -> HasilGabungan (bytes baru).

    `batas` (byte) hanya boleh MEMPERKETAT batas_byte() (dipakai ekspor monitoring agar satu PDF muat respons Vercel)."""
    from pypdf import PdfReader, PdfWriter

    dokumen = dokumen_lampiran(kredensial)
    tabel = rekap_tabel(kredensial)
    batas = batas_byte() if batas is None else min(batas, batas_byte())
    perkiraan = len(hasil_formulir.data) + sum(d.ukuran_byte for d in dokumen) + (tabel.dokumen.ukuran_byte if tabel else 0)
    if perkiraan > batas:
        raise LampiranGagal(
            f"Total ukuran formulir dan {len(dokumen)} lampiran ({perkiraan / 1048576:.1f} MB) melebihi batas satu file "
            f"PDF export ({batas / 1048576:.1f} MB). Kompres atau ganti file lampiran yang besar, lalu export ulang."
        )
    lampiran = [_muat(d) for d in dokumen]
    if tabel is not None:  # tabel rekap ditempatkan sebelum dokumen kelompok "Daftar Dokter & SIP"
        posisi = next((i for i, item in enumerate(lampiran) if KELOMPOK_JENIS.get(item.dokumen.jenis, KELOMPOK_LAIN) >= 2), len(lampiran))
        lampiran.insert(posisi, tabel)
    tidak_dilampirkan = Dokumen.objects.filter(kredensial=kredensial, is_current=False).count()

    formulir = PdfReader(io.BytesIO(hasil_formulir.data), strict=False)
    halaman_formulir = len(formulir.pages)
    # Jumlah halaman daftar dihitung dari tata letak sebenarnya (baris yang dibungkus lebih tinggi).
    halaman_daftar = len(_bagi_halaman(KOLOM_DAFTAR, _isi_daftar(lampiran)))
    berikutnya = halaman_formulir + halaman_daftar + 1
    for item in lampiran:
        item.halaman_awal = berikutnya
        berikutnya += item.jumlah_halaman
    daftar = _halaman_daftar(kredensial, versi, lampiran, tidak_dilampirkan, halaman_daftar)
    if len(daftar.pages) != halaman_daftar:  # pragma: no cover - penjaga konsistensi nomor halaman
        raise LampiranGagal("Halaman Daftar Lampiran tidak konsisten.")

    try:
        writer = PdfWriter(clone_from=formulir)  # formulir resmi + metadata-nya dibawa apa adanya
        _hapus_outline_null(writer)
        writer.add_outline_item("A. Formulir Kredensial PLKK", 0)
        writer.append(daftar)
        writer.add_outline_item("B. Daftar Lampiran", halaman_formulir)
        for nomor, item in enumerate(lampiran, start=1):
            writer.append(item.reader, import_outline=False)
            judul, _ = overlay.bersihkan_teks(f"Lampiran {nomor}: {item.dokumen.get_jenis_display()} - {item.dokumen.nama_file_asli}")
            writer.add_outline_item(judul, item.halaman_awal - 1)
        keluaran = io.BytesIO()
        writer.write(keluaran)
        data = keluaran.getvalue()
        total = len(PdfReader(io.BytesIO(data), strict=False).pages)
    except Exception as exc:  # noqa: BLE001 - lampiran yang lolos validasi tetapi gagal saat ditulis
        raise LampiranGagal("Lampiran tidak dapat digabung menjadi satu PDF (salah satu file bermasalah).") from exc
    if total != berikutnya - 1:
        raise LampiranGagal("Jumlah halaman PDF gabungan tidak sesuai perhitungan; export dibatalkan.")
    if len(data) > batas:
        raise LampiranGagal(
            f"PDF gabungan ({len(data) / 1048576:.1f} MB) melebihi batas satu file PDF export ({batas / 1048576:.1f} MB). "
            "Kompres atau ganti file lampiran yang besar, lalu export ulang."
        )
    return HasilGabungan(
        data=data,
        halaman_formulir=halaman_formulir,
        halaman_daftar=halaman_daftar,
        jumlah_halaman_total=total,
        lampiran=lampiran,
        tidak_dilampirkan=tidak_dilampirkan,
    )
