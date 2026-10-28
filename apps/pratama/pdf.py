"""PDF hasil Formulir Kredensialing PLKK Pratama, dibangun ulang dari data tersimpan setiap kali diminta.

Tidak ada tabel/berkas baru: isi PDF = Kredensial (snapshot) + FormulirPratama (identitas, jawaban) + skor yang
dihitung ulang di server oleh `scoring.hitung`. Tidak ada skor, nama pejabat, tanggal, atau tanda tangan yang
dikarang: isian pengesahan kosong tetap kosong. Struktur mengikuti sheet "PLKK Pratama" pada workbook sumber.
"""
import io
import os
from datetime import date
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import CondPageBreak, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import katalog
from .scoring import hitung
from .services import jenis_sah, label_jenis

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
         "November", "Desember"]
_FONT_DIR = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
_FONT = {"Vera": "Vera.ttf", "Vera-Bold": "VeraBd.ttf", "Vera-Italic": "VeraIt.ttf"}
_GARIS = colors.black


class PdfTidakBisaDibuat(Exception):
    """Hasil belum lengkap, sehingga tidak ada nilai akhir yang dapat dicetak."""


def _daftarkan_font():
    for nama, berkas in _FONT.items():
        if nama not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(nama, os.path.join(_FONT_DIR, berkas)))
    pdfmetrics.registerFontFamily("Vera", normal="Vera", bold="Vera-Bold", italic="Vera-Italic", boldItalic="Vera-Bold")


def _polos(teks):
    """Teks pengguna -> teks yang glyph-nya ada di font (selain itu '?'); baris baru dinormalkan."""
    glyph = pdfmetrics.getFont("Vera").face.charToGlyph
    return "".join(c if c == "\n" or ord(c) in glyph else "?"
                   for c in str(teks or "").replace("\r\n", "\n").replace("\r", "\n"))


def _aman(teks):
    """Seperti _polos, lalu di-escape untuk Paragraph."""
    return escape(_polos(teks)).replace("\n", "<br/>")


def _tanggal(iso):
    try:
        d = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or ""
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"


def _gaya():
    dasar = dict(fontName="Vera", fontSize=9, leading=12)
    return dict(
        judul=ParagraphStyle("judul", **{**dasar, "fontName": "Vera-Bold", "fontSize": 12, "leading": 16, "alignment": TA_CENTER}),
        sub=ParagraphStyle("sub", **{**dasar, "alignment": TA_CENTER}),
        h=ParagraphStyle("h", **{**dasar, "fontName": "Vera-Bold", "fontSize": 10, "leading": 13,
                                    "spaceBefore": 9, "spaceAfter": 4}),
        sel=ParagraphStyle("sel", **dasar),
        tebal=ParagraphStyle("tebal", **{**dasar, "fontName": "Vera-Bold"}),
        kecil=ParagraphStyle("kecil", **{**dasar, "fontSize": 7.5, "leading": 10}),
        tengah=ParagraphStyle("tengah", **{**dasar, "alignment": TA_CENTER}),
        tengah_tebal=ParagraphStyle("tengah_tebal", **{**dasar, "fontName": "Vera-Bold", "alignment": TA_CENTER}),
    )


class _KanvasBerhalaman(canvas.Canvas):
    """Canvas dua-lintasan agar footer memuat 'Halaman x dari y'."""
    judul_footer = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._halaman = []

    def showPage(self):
        self._halaman.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._halaman)
        for state in self._halaman:
            self.__dict__.update(state)
            self.setFont("Vera", 7.5)
            self.setFillColor(colors.black)
            self.drawString(15 * mm, 9 * mm, self.judul_footer)
            self.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Halaman {self._pageNumber} dari {total}")
            super().showPage()
        super().save()


def _tabel(data, lebar, *, header=1, extra=()):
    t = Table(data, colWidths=lebar, repeatRows=header, splitByRow=1, splitInRow=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, _GARIS), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), *extra]))
    return t


def _pilihan(daftar, terpilih):
    """Gaya cetak Excel untuk pilihan tunggal: '(•) Terpilih   ( ) Lain'."""
    return "<br/>".join(f"{'(•)' if x == terpilih else '( )'} {_aman(x)}" for x in daftar)


def bangun_pdf(kredensial):
    """Bytes PDF untuk satu Kredensial Pratama dengan isian lengkap. Raise PdfTidakBisaDibuat bila belum lengkap."""
    record = kredensial.pratama
    hasil = hitung(record.jawaban)
    if not record.selesai or not hasil["lengkap"]:
        raise PdfTidakBisaDibuat("Isian belum lengkap: nilai akhir belum dapat dicetak.")
    _daftarkan_font()
    g = _gaya()
    P = lambda teks, gaya="sel": Paragraph(teks, g[gaya])
    ident = record.identitas
    kantor = kredensial.faskes.kantor.nama if kredensial.faskes.kantor_id else ""
    if not jenis_sah(kredensial):
        raise PdfTidakBisaDibuat("Jenis faskes kredensial ini tidak sesuai formulir Pratama.")
    jenis_label = label_jenis(kredensial)
    faskes_baru = kredensial.is_faskes_baru
    keterangan_kode = " (kode sementara)" if kredensial.kode_sementara else " (diisi pengguna)"
    isi = [P("Formulir Kredensialing PLKK Pratama", "judul"),
           P(f"Periode {kredensial.periode}", "sub"), Spacer(1, 6)]

    # ----- Identitas faskes (nomor mengikuti sheet: 1-10) dan pemilik (1-3)
    meta = [[P("Kanwil", "tebal"), P(_aman(kredensial.wilayah_snapshot)),
             P("Kantor Cabang", "tebal"), P(_aman(kantor) or "—")],
            [P("Kode Faskes", "tebal"), P(_aman(kredensial.kode_faskes_snapshot) + (keterangan_kode if faskes_baru else "")),
             P("Periode (tahun)", "tebal"), P(str(kredensial.periode))]]
    isi += [_tabel(meta, [28 * mm, 55 * mm, 30 * mm, 67 * mm], header=0),
            CondPageBreak(32 * mm), P("Identitas PLKK", "h")]
    nilai = lambda kode: _aman(ident.get(kode, "")) or "—"
    baris = [("1", "Nama", _aman(kredensial.nama_faskes_snapshot)), ("2", "Alamat", nilai("alamat")),
             ("3", "Kode Pos", nilai("kode_pos")), ("4", "Nomor Telepon", nilai("nomor_telepon")),
             ("5", "Alamat e-mail", nilai("email")), ("6", "NPWP", nilai("npwp")),
             ("7", "Jenis", _pilihan(list(katalog.JENIS.values()), jenis_label)),
             ("8", "Status Kepemilikan", _pilihan(katalog.SUMBER["kepemilikan"], ident.get("status_kepemilikan", ""))),
             ("9", "Nama dokter penanggung jawab", nilai("dokter_penanggung_jawab")),
             ("10", "Nomor telepon dokter penanggung jawab", nilai("telepon_dokter"))]
    isi.append(_tabel([[P(n), P(l), P(v)] for n, l, v in baris], [10 * mm, 60 * mm, 110 * mm], header=0))
    if kredensial.dasar_formulir == "NAMA":
        isi.append(P("Jenis fasilitas ditentukan dari penanda pada nama faskes saat draft dibuat; ini bukan klasifikasi "
                     "resmi master faskes.", "kecil"))
    if faskes_baru:
        jenis_luar = "" if kredensial.jenis_faskes_snapshot in katalog.JENIS else (
            f" Jenis yang dipilih ({_aman(jenis_label)}) tidak tercantum pada pilihan Jenis formulir Pratama; kombinasi ini "
            "dikonfirmasi pengguna saat draft dibuat.")
        kode_teks = ("nama dan jenis diisi pengguna, belum diverifikasi, dan kode di atas adalah kode sementara internal, "
                     "bukan kode faskes resmi." if kredensial.kode_sementara else
                     "nama, kode faskes, dan jenis diisi pengguna dan belum diverifikasi.")
        isi.append(P("<b>Faskes Baru / Belum Diverifikasi.</b> Faskes ini tidak ada di daftar master saat draft dibuat: "
                     + kode_teks + jenis_luar, "kecil"))
    isi += [CondPageBreak(32 * mm), P("Identitas Pemilik", "h")]
    pemilik = [("1", "Nama Pemilik/Pimpinan", "nama_pemilik"), ("2", "Nomor Telepon/Handphone", "telepon_pemilik"),
               ("3", "Alamat e-mail", "email_pemilik")]
    isi.append(_tabel([[P(n), P(l), P(nilai(k))] for n, l, k in pemilik], [10 * mm, 60 * mm, 110 * mm], header=0))

    # ----- A. Legalitas (tanpa skor)
    isi += [CondPageBreak(32 * mm), P("A. ASPEK LEGALITAS", "h")]
    legal = [[P("No", "tebal"), P("Butir", "tebal"), P("Jawaban", "tebal")]]
    for n, item in enumerate(katalog.LEGALITAS, 1):
        pil = next(p for p in item["pilihan"] if p["kode"] == record.jawaban[item["kode"]])
        legal.append([P(str(n)), P(_aman(item["label"])), P(_pilihan([p["label"] for p in item["pilihan"]], pil["label"]))])
    isi.append(_tabel(legal, [10 * mm, 110 * mm, 60 * mm]))
    isi.append(P("Aspek legalitas tidak menambah skor.", "kecil"))

    # ----- B, C, D: butir, jawaban, skor; baris 'Nilai Aspek'
    judul_excel = {"sdm": "B. ASPEK SUMBER DAYA MANUSIA", "sarpras": "C. ASPEK SARANA DAN PRASARANA",
                   "lainnya": "D. ASPEK LAINNYA"}
    for aspek, ringkas in zip(katalog.ASPEK, hasil["aspek"]):
        rows, kelompok, no, kelompok_baris = [[P("No", "tebal"), P("Kategori", "tebal"), P("Pemantauan", "tebal"),
                                              P("Skor", "tebal")]], None, 0, []
        for item in aspek["items"]:
            if aspek["kode"] != "lainnya" and item["kelompok"] != kelompok:
                kelompok, no = item["kelompok"], 0
                kelompok_baris.append(len(rows))
                rows.append([P(_aman(kelompok), "tebal"), "", "", ""])
            no += 1
            pil = next(p for p in item["pilihan"] if p["kode"] == record.jawaban[item["kode"]])
            rows.append([P(str(no)), P(_aman(item["label"])), P(_aman(katalog.label_pilihan(pil))), P(str(pil["skor"]))])
        rows.append([P(f"Nilai Aspek ({'abc'[hasil['aspek'].index(ringkas)]})", "tebal"), "", "",
                     P(str(ringkas["nilai"]), "tebal")])
        gaya_extra = [("SPAN", (0, i), (-1, i)) for i in kelompok_baris] + [
            ("NOSPLIT", (0, i), (-1, i + 1)) for i in kelompok_baris] + [
            ("SPAN", (0, len(rows) - 1), (2, len(rows) - 1)),
            ("NOSPLIT", (0, len(rows) - 2), (-1, len(rows) - 1))]
        isi += [CondPageBreak(32 * mm), P(judul_excel[aspek["kode"]], "h"),
                _tabel(rows, [10 * mm, 80 * mm, 76 * mm, 14 * mm], extra=gaya_extra)]
        isi.append(P(f"Nilai maksimum aspek {aspek['maksimum']}; bobot {aspek['bobot']}.", "kecil"))

    # ----- Rekap nilai akhir, rumus, kriteria
    rekap = [[P("No<br/>(p)", "tebal"), P("Nilai Aspek<br/>(q)", "tebal"), P("Total Nilai<br/>(r)", "tebal"),
              P("Bobot<br/>(s)", "tebal"), P("Nilai Akhir<br/>(t) = (r) x (s)", "tebal")]]
    for n, (huruf, r) in enumerate(zip("abc", hasil["aspek"]), 1):
        rekap.append([P(str(n)), P(huruf), P(str(r["nilai"])), P(str(r["bobot"])), P(str(r["berbobot"]))])
    rekap.append([P("Total Nilai Akhir", "tebal"), "", "", "", P(str(hasil["total"]), "tebal")])
    rumus = (f"Nilai Kredensial = (Total Nilai Akhir/{hasil['maksimum']}) x 100% = "
             f"{hasil['total']}/{hasil['maksimum']} x 100% = {str(hasil['persentase']).replace('.', ',')}%")
    kriteria = [[P("No", "tebal"), P("NILAI KREDENSIALING", "tebal"), P("KRITERIA", "tebal")],
                [P("1"), P("> 75%"), P("A")], [P("2"), P("50% - 75%"), P("B")], [P("3"), P("< 50%"), P("C")]]
    baris_kategori = {"A": 1, "B": 2, "C": 3}[hasil["kategori"]]
    isi.append(KeepTogether([
        P("REKAP NILAI", "h"),
        _tabel(rekap, [15 * mm, 35 * mm, 35 * mm, 25 * mm, 70 * mm],
               extra=[("SPAN", (0, 4), (3, 4))]),
        Spacer(1, 6), P(rumus, "tebal"),
        P(f"Hasil: <b>{str(hasil['persentase']).replace('.', ',')}% — Kriteria {hasil['kategori']}</b> "
          f"(total {hasil['total']} dari maksimum {hasil['maksimum']}).", "sel"),
        Spacer(1, 6), _tabel(kriteria, [15 * mm, 60 * mm, 40 * mm],
                               extra=[("BOX", (0, baris_kategori), (-1, baris_kategori), 1, _GARIS)]),
        P("Kriteria yang berlaku ditandai. Batas dihitung sebelum pembulatan: tepat 75% termasuk B, tepat 50% termasuk B.",
          "kecil")]))

    # ----- Pengesahan: hanya isian yang benar-benar tersimpan
    lokasi = ", ".join(x for x in (ident.get("kota_penilaian", ""), _tanggal(ident.get("tanggal_penilaian", ""))) if x)
    kosong = "................................................"
    tim = _aman(ident.get("tim_penilai", "")) or kosong
    kepala = _aman(ident.get("kepala_kantor", "")) or kosong
    jabatan_tim = _aman(ident.get("jabatan_tim", "")) or "........................"
    ttd = Table([[P(_aman(lokasi) or "(Nama Kab/Kota, tanggal)", "tengah"), ""],
                 [P("Tim Penilai", "tengah_tebal"), P("Menyetujui,", "tengah_tebal")],
                 [Spacer(1, 60), Spacer(1, 60)],
                 [P(f"({tim})", "tengah"), P(f"({kepala})", "tengah")],
                 [P(f"Jabatan: {jabatan_tim}", "tengah"), P("Jabatan: Kepala", "tengah")]],
                colWidths=[90 * mm, 90 * mm])
    ttd.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    isi.append(KeepTogether([P("PENGESAHAN", "h"), ttd, Spacer(1, 4),
        P("Menyetujui: Kepala Kantor Cabang (jabatan: Kepala). Ruang tanda tangan dibiarkan kosong; dokumen ini tidak "
          "memuat tanda tangan atau persetujuan resmi.", "kecil")]))
    isi.append(Spacer(1, 6))
    isi.append(P(f"Sumber formulir: {katalog.SUMBER['sumber']}, sheet {katalog.SUMBER['sheet']}. "
                 f"Isian revisi {record.revisi}, disimpan {record.updated_at:%d-%m-%Y %H:%M} UTC. "
                 f"Versi katalog {record.versi_katalog[:12]}.", "kecil"))

    buf = io.BytesIO()
    judul_footer = f"Kredensialing PLKK Pratama · {kredensial.kode_faskes_snapshot} · Periode {kredensial.periode}"
    kanvas = type("Kanvas", (_KanvasBerhalaman,), {"judul_footer": _polos(judul_footer)})
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
                      title=f"Formulir Kredensialing PLKK Pratama - {kredensial.kode_faskes_snapshot} - {kredensial.periode}",
                      author="", subject="Hasil kredensialing PLKK Pratama").build(isi, canvasmaker=kanvas)
    return buf.getvalue()
