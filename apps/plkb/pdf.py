"""PLKB PDF built read-only from the same result context as HTML; no RS/Pratama PDF changes."""
import io
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import katalog, services
from .forms import FormulirPLKBForm


class PdfBelumLengkap(Exception):
    pass


def bangun_pdf(record):
    context = services.hasil(record)
    # Revalidate completeness rather than trusting a stored Boolean on its own.
    form = FormulirPLKBForm({**record.identitas, **record.jawaban, "revisi": record.revisi}, record=record, lengkap=True)
    if not record.selesai or not context["hasil"]["lengkap"] or not form.is_valid():
        raise PdfBelumLengkap
    fonts = Path(reportlab.__file__).parent / "fonts"
    for name, filename in (("PLKBVera", "Vera.ttf"), ("PLKBVeraBold", "VeraBd.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(fonts / filename)))
    pdfmetrics.registerFontFamily("PLKBVera", normal="PLKBVera", bold="PLKBVeraBold")
    styles = {
        "body": ParagraphStyle("PLKBBody", fontName="PLKBVera", fontSize=9, leading=12, splitLongWords=True),
        "bold": ParagraphStyle("PLKBBold", fontName="PLKBVeraBold", fontSize=9, leading=12),
        "center": ParagraphStyle("PLKBCenter", fontName="PLKBVera", fontSize=9, leading=12, alignment=TA_CENTER),
        "h": ParagraphStyle("PLKBHeading", fontName="PLKBVeraBold", fontSize=10, leading=13,
                            spaceBefore=9, spaceAfter=4, keepWithNext=True),
        "title": ParagraphStyle("PLKBTitle", fontName="PLKBVeraBold", fontSize=12, leading=16, alignment=TA_CENTER),
        "small": ParagraphStyle("PLKBSmall", fontName="PLKBVera", fontSize=7.5, leading=10),
    }

    def p(text, style="body"):
        return Paragraph(escape("" if text is None else str(text)).replace("\n", "<br/>"), styles[style])

    def table(rows, widths, header=True):
        result = Table([[p(cell, "bold" if header and index == 0 else "body") for cell in row]
                        for index, row in enumerate(rows)], colWidths=[w * mm for w in widths],
                       repeatRows=1 if header else 0, splitByRow=1, splitInRow=1)
        commands = [("GRID", (0, 0), (-1, -1), .4, colors.black),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
        result.setStyle(TableStyle(commands))
        return result

    result = context["hasil"]
    story = [p("BPJS Ketenagakerjaan", "small"), Spacer(1, 4),
             p("Formulir Penilaian Kredensial PLKB", "title"), Spacer(1, 8),
             table([("Kanwil", record.wilayah_snapshot), ("Kantor Cabang", record.kantor_snapshot),
                    ("Periode (Tahun)", record.periode)], [48, 132], header=False),
             p("Identitas PLKB", "h"),
             table([("Nama PLKB", record.nama), *context["identitas"]], [60, 120], header=False),
             p("Identitas Pemilik", "h"), table(context["pemilik"], [60, 120], header=False)]
    for title, rows in context["bagian"]:
        story.append(p(title, "h"))
        group, group_rows = None, []
        # Retain worksheet subgroup order and labels; no generated medical indicators.
        for row in rows:
            if row["kelompok"] != group:
                if group_rows:
                    story.append(table([("Indikator", "Pemantauan", "Nilai"), *group_rows], [94, 66, 20]))
                    group_rows = []
                group = row["kelompok"]
                if group:
                    story.append(p(group, "h"))
            group_rows.append((row["label"], row["jawaban"], "—" if row["skor"] is None else str(row["skor"])))
        if group_rows:
            story.append(table([("Indikator", "Pemantauan", "Nilai"), *group_rows], [94, 66, 20]))
        if title.startswith("A."):
            story.append(p("Legalitas dicatat terpisah tanpa bobot; tidak menambah nilai.", "small"))
    recap = [("Aspek", "Total Nilai", "Bobot", "Nilai Akhir")]
    recap += [(a["label"], a["nilai"], a["bobot"], a["berbobot"]) for a in result["aspek"]]
    percent = str(result["persentase"]).replace(".", ",")
    story.append(KeepTogether([p("Rekapitulasi", "h"), table(recap, [93, 30, 22, 35]),
              p(f"Total Nilai Akhir: {result['total']} / {result['maksimum']}"),
              p(f"Nilai Kredensial = (Total Nilai Akhir/242) × 100% = {percent}%"),
              p(f"Hasil: {percent}% — Kategori {result['kategori']}", "h"),
              table([("Nilai Kredensialing", "Kriteria"), *katalog.SUMBER["kategori"]], [120, 60]),
              p("Kategori dihitung sebelum pembulatan; tepat 50% dan tepat 75% termasuk B.", "small")]))
    identity = record.identitas
    location = ", ".join(filter(None, [identity.get("kota_penilaian"), identity.get("tanggal_penilaian")]))
    signature_heading = [p("Pengesahan", "h"), p(location or "(Nama Kab/Kota, tanggal)", "center")]
    signatures = [
        [p("Tim Penilai", "center"), p("Menyetujui,", "center")],
        [Spacer(1, 60), Spacer(1, 60)],
        [p(identity.get("tim_penilai") or "(Nama Tim Penilai)", "center"),
         p(identity.get("kepala_kantor") or "(Nama Kepala Kantor Cabang)", "center")],
        [p("Jabatan: " + (identity.get("jabatan_tim") or "........................"), "center"), p("Kepala", "center")],
    ]
    signature_table = Table(signatures, colWidths=[90 * mm, 90 * mm])
    signature_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(KeepTogether([*signature_heading, signature_table, Spacer(1, 10),
              p(f"Sumber: {katalog.SUMBER['sumber']}, sheet PLKB. Revisi {record.revisi}.", "small"),
              p("Rentang instruktur 1–3 dan 3–6 dipertahankan sesuai PLKB!C35:C36.", "small"),
              p(f"Versi katalog {record.versi_katalog}", "small")]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("PLKBVera", 7.5)
        canvas.setFillColor(colors.black)
        canvas.drawString(15 * mm, 10 * mm, f"Kredensial PLKB · Periode {record.periode}")
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Halaman {doc.page}")
        canvas.restoreState()

    output = io.BytesIO()
    SimpleDocTemplate(output, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=14 * mm, bottomMargin=18 * mm,
                      title=f"Kredensial PLKB — {record.nama} — {record.periode}",
                      author="BPJS Ketenagakerjaan").build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
