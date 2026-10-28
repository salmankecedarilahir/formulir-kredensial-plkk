"""PLKB PDF built read-only from the same result context as HTML; no RS/Pratama PDF changes."""
import io
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import katalog, services
from .forms import FormulirPLKBForm

HIJAU = colors.HexColor("#0f766e")
ABU = colors.HexColor("#eef2f6")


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
        "body": ParagraphStyle("PLKBBody", fontName="PLKBVera", fontSize=9, leading=13, splitLongWords=True),
        "h": ParagraphStyle("PLKBHeading", fontName="PLKBVeraBold", fontSize=11, leading=15,
                            textColor=HIJAU, spaceBefore=12, spaceAfter=6, keepWithNext=True),
        "title": ParagraphStyle("PLKBTitle", fontName="PLKBVeraBold", fontSize=16, leading=21, alignment=TA_CENTER),
        "small": ParagraphStyle("PLKBSmall", fontName="PLKBVera", fontSize=7, leading=10, textColor=colors.HexColor("#616e7c")),
    }

    def p(text, style="body"):
        return Paragraph(escape("" if text is None else str(text)).replace("\n", "<br/>"), styles[style])

    def table(rows, widths, header=True):
        result = Table([[p(cell) for cell in row] for row in rows], colWidths=[w * mm for w in widths],
                       repeatRows=1 if header else 0, splitByRow=1, splitInRow=1)
        commands = [("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#d9e2ec")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
        if header:
            commands.append(("BACKGROUND", (0, 0), (-1, 0), ABU))
        result.setStyle(TableStyle(commands))
        return result

    result = context["hasil"]
    story = [Image(str(settings.BASE_DIR / "static/images/bpjs-ketenagakerjaan-logo.webp"), width=68 * mm, height=15.78 * mm),
             p("BPJS Ketenagakerjaan", "small"), Spacer(1, 10),
             p("Formulir Penilaian Kredensial PLKB", "title"), Spacer(1, 10),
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
    story += [p("Rekapitulasi", "h"), table(recap, [93, 30, 22, 35]),
              p(f"Total Nilai Akhir: {result['total']} / {result['maksimum']}"),
              p(f"Nilai Kredensial = (Total Nilai Akhir/242) × 100% = {percent}%"),
              p(f"Hasil: {percent}% — Kategori {result['kategori']}", "h"),
              table([("Nilai Kredensialing", "Kriteria"), *katalog.SUMBER["kategori"]], [120, 60]),
              p("Kategori dihitung sebelum pembulatan; tepat 50% dan tepat 75% termasuk B.", "small"),
              p("Pengesahan", "h")]
    identity = record.identitas
    location = ", ".join(filter(None, [identity.get("kota_penilaian"), identity.get("tanggal_penilaian")]))
    story.append(p(location or "(Nama Kab/Kota, tanggal)"))
    signatures = [
        [p("Tim Penilai"), p("Menyetujui,")],
        [Spacer(1, 38), Spacer(1, 38)],
        [p(identity.get("tim_penilai") or "(Nama Tim Penilai)"), p(identity.get("kepala_kantor") or "(Nama Kepala Kantor Cabang)")],
        [p("Jabatan: " + (identity.get("jabatan_tim") or "........................")), p("Kepala")],
    ]
    signature_table = Table(signatures, colWidths=[90 * mm, 90 * mm], splitInRow=1)
    signature_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [signature_table, Spacer(1, 10), p(f"Sumber: {katalog.SUMBER['sumber']}, sheet PLKB. Revisi {record.revisi}.", "small"),
              p("Rentang instruktur 1–3 dan 3–6 dipertahankan sesuai PLKB!C35:C36.", "small"),
              p(f"Versi katalog {record.versi_katalog}", "small")]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("PLKBVera", 8)
        canvas.setFillColor(HIJAU)
        canvas.drawString(15 * mm, 10 * mm, f"Kredensial PLKB · Periode {record.periode}")
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Halaman {doc.page}")
        canvas.restoreState()

    output = io.BytesIO()
    SimpleDocTemplate(output, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=14 * mm, bottomMargin=18 * mm,
                      title=f"Kredensial PLKB — {record.nama} — {record.periode}",
                      author="BPJS Ketenagakerjaan").build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
