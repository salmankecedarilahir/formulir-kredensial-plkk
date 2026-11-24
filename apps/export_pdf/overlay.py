"""Rendering overlay di atas template PDF resmi (fungsi murni: bytes masuk, bytes keluar).

    buat_pdf(template_bytes, isian, footer=...)  -> HasilPDF

Langkah:
  1. template dibaca dari BYTES (pemanggil sudah memeriksa SHA-256-nya); file template tidak pernah
     dibuka di sini, apalagi ditulis;
  2. reportlab menggambar satu halaman overlay TRANSPARAN per halaman template (ukuran halaman sama),
     hanya berisi isian menurut apps/export_pdf/mapping.py;
  3. pypdf menempelkan overlay di ATAS isi halaman template (merge_page; isi template tetap vektor,
     tidak dirasterisasi; hanya placeholder pengesahan terisi yang diganti);
  4. hasil dibaca ulang: jumlah dan ukuran halaman wajib sama dengan template.

Font: Helvetica / Helvetica-Bold (14 font standar PDF; tidak di-embed, tidak ada file font di repository).
Teks disaring ke karakter WinAnsi (cp1252: huruf Latin termasuk aksen, angka, tanda baca umum); karakter
lain diganti "?" dan dicatat sebagai peringatan. Tanda centang digambar sebagai garis vektor (tidak
bergantung font).

Teks terlalu panjang: diperkecil bertahap sampai `ukuran_min` (Multibaris: dibungkus ke baris yang tersedia),
lalu dipotong dengan "..." dan dicatat sebagai peringatan PERLU REVIEW. Teks tidak pernah keluar dari kotaknya.
"""

import io
import unicodedata
from dataclasses import dataclass, field

from . import mapping

FONT = "Helvetica"
FONT_TEBAL = "Helvetica-Bold"
TINGGI_HURUF_KAPITAL = 0.718  # CapHeight Helvetica (AFM) / 1000: dipakai menengahkan teks secara vertikal
LANGKAH_UKURAN = 0.25
ELIPSIS = "..."
WARNA_FOOTER = (0.35, 0.35, 0.35)

LABEL_ISIAN = {
    "identitas.nama": "Identitas PLKK - Nama",
    "identitas.alamat": "Identitas PLKK - Alamat",
    "identitas.kode_pos": "Identitas PLKK - Kode Pos",
    "identitas.nomor_telepon": "Identitas PLKK - Nomor Telepon",
    "identitas.email": "Identitas PLKK - Alamat e-mail",
    "identitas.npwp": "Identitas PLKK - NPWP",
    "identitas.nama_dokter_penanggung_jawab": "Identitas PLKK - Nama dokter penanggung jawab",
    "identitas.nomor_telepon_dokter_penanggung_jawab": "Identitas PLKK - Nomor telepon dokter penanggung jawab",
    "pemilik.nama_pemilik_pimpinan": "Identitas Pemilik - Nama Pemilik/Pimpinan",
    "pemilik.nomor_telepon": "Identitas Pemilik - Nomor Telepon/Handphone",
    "pemilik.email": "Identitas Pemilik - Alamat e-mail",
}


class GenerasiPDFGagal(Exception):
    """PDF tidak dapat dibuat (isian tidak lengkap/tidak dikenal, template rusak, hasil tidak valid)."""


@dataclass
class HasilPDF:
    data: bytes
    jumlah_halaman: int
    ukuran_halaman: list
    peringatan: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Teks
# ---------------------------------------------------------------------------


def lebar_teks(teks, font, ukuran):
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return stringWidth(teks, font, ukuran)


def bersihkan_teks(teks, *, satu_baris=True):
    """(teks aman untuk font standar PDF, True bila ada karakter yang diganti)."""
    teks = unicodedata.normalize("NFC", str(teks or ""))
    teks = teks.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    if satu_baris:
        teks = " ".join(teks.split())
    else:
        teks = "\n".join(" ".join(baris.split()) for baris in teks.split("\n"))
        teks = "\n".join(baris for baris in teks.split("\n") if baris)
    diganti = False
    hasil = []
    for ch in teks:
        if ch != "\n" and unicodedata.category(ch)[0] == "C":
            diganti = True
            continue
        try:
            ch.encode("cp1252")
        except UnicodeEncodeError:
            ch, diganti = "?", True
        hasil.append(ch)
    return "".join(hasil), diganti


def _potong(teks, font, ukuran, lebar):
    """Potong teks + "..." agar muat `lebar`."""
    if lebar_teks(teks, font, ukuran) <= lebar:
        return teks
    while teks and lebar_teks(teks.rstrip() + ELIPSIS, font, ukuran) > lebar:
        teks = teks[:-1]
    return teks.rstrip() + ELIPSIS


def muat_satu_baris(teks, font, ukuran, ukuran_min, lebar):
    """(ukuran font, teks, terpotong) agar teks muat dalam `lebar`."""
    while lebar_teks(teks, font, ukuran) > lebar and ukuran - LANGKAH_UKURAN >= ukuran_min - 1e-9:
        ukuran = round(ukuran - LANGKAH_UKURAN, 2)
    if lebar_teks(teks, font, ukuran) <= lebar:
        return ukuran, teks, False
    return ukuran, _potong(teks, font, ukuran, lebar), True


def _bungkus(teks, font, ukuran, lebar):
    """Bungkus per kata (kata yang lebih panjang dari `lebar` dipecah per karakter)."""
    baris = []
    for paragraf in teks.split("\n"):
        sekarang = ""
        for kata in paragraf.split(" "):
            calon = f"{sekarang} {kata}".strip()
            if lebar_teks(calon, font, ukuran) <= lebar:
                sekarang = calon
                continue
            if sekarang:
                baris.append(sekarang)
            sekarang = ""
            while lebar_teks(kata, font, ukuran) > lebar:
                n = len(kata)
                while n > 1 and lebar_teks(kata[:n], font, ukuran) > lebar:
                    n -= 1
                baris.append(kata[:n])
                kata = kata[n:]
            sekarang = kata
        if sekarang:
            baris.append(sekarang)
    return baris


def muat_multibaris(teks, font, ukuran, ukuran_min, lebar, jumlah_baris):
    """(ukuran font, [baris], terpotong) agar teks muat dalam `jumlah_baris` baris selebar `lebar`."""
    while True:
        baris = _bungkus(teks, font, ukuran, lebar)
        if len(baris) <= jumlah_baris:
            return ukuran, baris, False
        if ukuran - LANGKAH_UKURAN < ukuran_min - 1e-9:
            break
        ukuran = round(ukuran - LANGKAH_UKURAN, 2)
    sisa = " ".join(baris[jumlah_baris - 1 :])
    baris = baris[: jumlah_baris - 1] + [_potong(sisa + ELIPSIS, font, ukuran, lebar)]
    return ukuran, baris, True


# ---------------------------------------------------------------------------
# Gambar elemen
# ---------------------------------------------------------------------------


def _baseline(y_tengah, ukuran):
    return y_tengah - TINGGI_HURUF_KAPITAL * ukuran / 2


def _gambar_teks(c, item, teks, label, peringatan, *, warna=(0, 0, 0)):
    teks, diganti = bersihkan_teks(teks)
    if diganti:
        peringatan.append(f"{label}: karakter yang tidak didukung font PDF diganti \"?\" (perlu review).")
    font = FONT_TEBAL if item.tebal else FONT
    ukuran, teks, terpotong = muat_satu_baris(teks, font, item.ukuran, item.ukuran_min, item.lebar)
    if terpotong:
        peringatan.append(f"{label}: teks terlalu panjang untuk kotak formulir sehingga dipotong (perlu review).")
    c.setFillColorRGB(*warna)
    c.setFont(font, ukuran)
    y = _baseline(item.y, ukuran)
    if item.rata == mapping.TENGAH:
        c.drawCentredString(item.x + item.lebar / 2, y, teks)
    elif item.rata == mapping.KANAN:
        c.drawRightString(item.x + item.lebar, y, teks)
    else:
        c.drawString(item.x, y, teks)


def _gambar_multibaris(c, item, teks, label, peringatan):
    teks, diganti = bersihkan_teks(teks, satu_baris=False)
    if diganti:
        peringatan.append(f"{label}: karakter yang tidak didukung font PDF diganti \"?\" (perlu review).")
    ukuran, baris, terpotong = muat_multibaris(teks, FONT, item.ukuran, item.ukuran_min, item.lebar, len(item.y_baris))
    if terpotong:
        peringatan.append(f"{label}: teks terlalu panjang untuk {len(item.y_baris)} baris formulir sehingga dipotong (perlu review).")
    c.setFillColorRGB(0, 0, 0)
    c.setFont(FONT, ukuran)
    for y, isi in zip(item.y_baris, baris):
        c.drawString(item.x, _baseline(y, ukuran), isi)


def _gambar_tanda(c, tanda):
    """Tanda centang vektor dalam kotak `tanda.ukuran` berpusat di (x, y)."""
    s = tanda.ukuran
    path = c.beginPath()
    path.moveTo(tanda.x - 0.45 * s, tanda.y + 0.02 * s)
    path.lineTo(tanda.x - 0.12 * s, tanda.y - 0.4 * s)
    path.lineTo(tanda.x + 0.48 * s, tanda.y + 0.45 * s)
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(1.3)
    c.setLineCap(1)
    c.setLineJoin(1)
    c.drawPath(path, stroke=1, fill=0)


def _rencana(isian, *, sebagian=False):
    """Kelompokkan perintah gambar per halaman. Isian harus LENGKAP dan hanya memakai kunci mapping.

    `sebagian=True` (hanya render baca-saja ekspor monitoring, apps/export_pdf/baca_saja.py): kunci yang tidak ada
    dibiarkan kosong pada template, dan pilihan tanpa nilai butir hanya diberi tanda (kolom Nilai kosong). Kunci asing
    dan pilihan yang bukan opsi template tetap ditolak. Export resmi selalu memakai mode lengkap.
    """
    kurang = [] if sebagian else sorted(set(mapping.MAPPING) - set(isian))
    asing = sorted(set(isian) - set(mapping.MAPPING))
    if kurang or asing:
        raise GenerasiPDFGagal(f"Isian tidak sesuai mapping (kurang: {kurang[:5]}, tidak dikenal: {asing[:5]}).")
    per_halaman = {}
    for kunci, item in mapping.MAPPING.items():
        if kunci not in isian:
            continue
        nilai = isian[kunci]
        if isinstance(item, mapping.Pilihan):
            if not isinstance(nilai, dict) or nilai.get("pilihan") not in item.opsi:
                raise GenerasiPDFGagal(f"Pilihan untuk {kunci} tidak valid: {nilai!r}.")
            tanda = item.opsi[nilai["pilihan"]]
            per_halaman.setdefault(tanda.halaman, []).append(("tanda", tanda, None, kunci))
            if item.nilai is not None and not (sebagian and nilai.get("nilai") is None):
                if nilai.get("nilai") is None:
                    raise GenerasiPDFGagal(f"Nilai untuk {kunci} belum ada.")
                per_halaman.setdefault(item.nilai.halaman, []).append(("teks", item.nilai, str(nilai["nilai"]), kunci))
            if nilai.get("keterangan") and item.keterangan_x is not None:
                keterangan = mapping.Teks(tanda.halaman, item.keterangan_x, tanda.y, item.keterangan_lebar, ukuran=7.0, ukuran_min=5.5)
                per_halaman.setdefault(tanda.halaman, []).append(("teks", keterangan, nilai["keterangan"], kunci))
        elif isinstance(item, mapping.Multibaris):
            per_halaman.setdefault(item.halaman, []).append(("multibaris", item, nilai, kunci))
        else:
            if not isinstance(nilai, str):
                raise GenerasiPDFGagal(f"Isian {kunci} harus teks.")
            per_halaman.setdefault(item.halaman, []).append(("teks", item, nilai, kunci))
    return per_halaman


def render_overlay(isian, ukuran_halaman, *, footer=None, pengesahan=None, sebagian=False):
    """PDF overlay (bytes) dengan halaman sebanyak `ukuran_halaman`, dan daftar peringatan."""
    from reportlab.pdfgen import canvas

    if len(ukuran_halaman) != mapping.JUMLAH_HALAMAN:
        raise GenerasiPDFGagal(
            f"Template memiliki {len(ukuran_halaman)} halaman; mapping dibuat untuk {mapping.JUMLAH_HALAMAN} halaman."
        )
    per_halaman = _rencana(isian, sebagian=sebagian)
    peringatan = []
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=ukuran_halaman[0], invariant=1, pageCompression=1)
    for nomor, ukuran in enumerate(ukuran_halaman, start=1):
        c.setPageSize(ukuran)
        for jenis, item, nilai, kunci in per_halaman.get(nomor, []):
            label = LABEL_ISIAN.get(kunci, kunci)
            if jenis == "tanda":
                _gambar_tanda(c, item)
            elif jenis == "multibaris":
                _gambar_multibaris(c, item, nilai, label, peringatan)
            else:
                _gambar_teks(c, item, nilai, label, peringatan)
        if nomor == 4 and pengesahan:
            from .pengesahan import gambar
            gambar(c, pengesahan, peringatan)
        if footer:
            teks = footer.replace("{halaman}", str(nomor)).replace("{jumlah}", str(len(ukuran_halaman)))
            _gambar_teks(c, mapping.FOOTER[nomor - 1], teks, "Catatan kendali dokumen", peringatan, warna=WARNA_FOOTER)
        c.showPage()
    c.save()
    return buffer.getvalue(), peringatan


# ---------------------------------------------------------------------------
# PDF akhir
# ---------------------------------------------------------------------------


def _ukuran(page):
    box = page.mediabox
    return (float(box.width), float(box.height))


def buat_pdf(template_bytes, isian, *, footer=None, metadata=None, pengesahan=None, sebagian=False):
    """Template resmi (bytes) + isian -> HasilPDF (file BARU). Template tidak diubah. `sebagian`: lihat _rencana."""
    from pypdf import PdfReader, PdfWriter

    try:
        template = PdfReader(io.BytesIO(template_bytes), strict=False)
        ukuran_halaman = [_ukuran(p) for p in template.pages]
    except Exception as exc:  # noqa: BLE001 - pypdf melempar berbagai error untuk file rusak
        raise GenerasiPDFGagal("Template PDF resmi tidak dapat dibaca.") from exc
    if any(p.get("/Rotate", 0) for p in template.pages):
        raise GenerasiPDFGagal("Template PDF resmi memiliki halaman berotasi; mapping tidak berlaku.")

    overlay_bytes, peringatan = render_overlay(isian, ukuran_halaman, footer=footer, pengesahan=pengesahan,
                                               sebagian=sebagian)
    overlay = PdfReader(io.BytesIO(overlay_bytes))
    writer = PdfWriter(clone_from=template)
    if pengesahan:
        from .pengesahan import hapus_placeholder
        hapus_placeholder(writer.pages[3], writer, pengesahan)
    for halaman, lapisan in zip(writer.pages, overlay.pages):
        halaman.merge_page(lapisan)  # isi template dibungkus q/Q, overlay digambar di atasnya
    if metadata:
        writer.add_metadata(metadata)
    keluaran = io.BytesIO()
    writer.write(keluaran)
    data = keluaran.getvalue()

    # Periksa hasil: dapat dibuka, jumlah & ukuran halaman sama dengan template.
    try:
        hasil = PdfReader(io.BytesIO(data), strict=False)
        ukuran_hasil = [_ukuran(p) for p in hasil.pages]
    except Exception as exc:  # noqa: BLE001
        raise GenerasiPDFGagal("PDF hasil export tidak dapat dibaca ulang.") from exc
    if ukuran_hasil != ukuran_halaman:
        raise GenerasiPDFGagal("Jumlah/ukuran halaman PDF hasil export berbeda dari template resmi.")
    return HasilPDF(data=data, jumlah_halaman=len(ukuran_hasil), ukuran_halaman=ukuran_hasil, peringatan=peringatan)
