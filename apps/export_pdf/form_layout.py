"""Flowing official-form tables for Pratama/PLKB only (not the RS overlay).

Layout contains no scoring rules: every printed weight/value comes from the
existing catalogue/result supplied by the two PDF adapters.
"""
import io
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, CondPageBreak, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
         "November", "Desember"]


def tanggal_panjang(iso):
    """Tanggal pengesahan "2026-11-10" -> "10 November 2026" (nilai bukan tanggal ISO dicetak apa adanya)."""
    try:
        d = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or ""
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"


class FormLayout:
    width = 180 * mm
    columns = [12 * mm, 50 * mm, 74 * mm, 22 * mm, 22 * mm]

    def __init__(self, title):
        for name, filename in (("FormVera", "Vera.ttf"), ("FormVeraBold", "VeraBd.ttf")):
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(Path(reportlab.__file__).parent / "fonts" / filename)))
        self.glyphs = pdfmetrics.getFont("FormVera").face.charToGlyph
        self.title = title
        base = dict(fontName="Times-Roman", fontSize=9.5, leading=11.5, textColor=colors.black)
        self.styles = {
            "body": ParagraphStyle("form-body", **base),
            "bold": ParagraphStyle("form-bold", **{**base, "fontName": "Times-Bold"}),
            "center": ParagraphStyle("form-center", **base, alignment=TA_CENTER),
            "head": ParagraphStyle("form-head", **{**base, "fontName": "Times-Bold"}, alignment=TA_CENTER),
            "right": ParagraphStyle("form-right", **{**base, "fontName": "Times-Bold"}, alignment=TA_RIGHT),
            "section": ParagraphStyle("form-section", **{**base, "fontName": "Times-Bold", "fontSize": 10},
                                      spaceBefore=9, spaceAfter=3),
            "title": ParagraphStyle("form-title", **{**base, "fontName": "Times-Bold", "fontSize": 12,
                                      "leading": 16}, alignment=TA_CENTER, spaceAfter=12),
        }
        self.story = [self.p(title, "title")]

    def p(self, value, style="body"):
        """Escape data; retain existing Vera glyph coverage using serif + glyph fallback."""
        value = str(value if value is not None else "").replace("\r\n", "\n").replace("\r", "\n")
        parts = []
        for char in value:
            if char == "\n":
                parts.append("<br/>")
                continue
            if ord(char) not in self.glyphs:
                char = "?"
            try:
                char.encode("cp1252")
                serif = char != "•"  # Embedded bullet is searchable; base-14 bullet extracts as DEL in pypdf.
            except UnicodeEncodeError:
                serif = False
            if serif:
                parts.append(escape(char))
            else:
                font = "FormVeraBold" if style in {"bold", "head", "right", "section", "title"} else "FormVera"
                parts.append(f'<font name="{font}">{escape(char)}</font>')
        return Paragraph("".join(parts), self.styles[style])

    @staticmethod
    def marker(selected):
        return "(•)" if selected else "( )"

    def table(self, rows, widths, *, header=0, commands=(), split_in_row=False):
        t = Table(rows, colWidths=widths, repeatRows=header, splitByRow=1, splitInRow=int(split_in_row), hAlign="LEFT")
        t.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), .45, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 1.4), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.4),
            *commands]))
        return t

    def section(self, title, table, first_rows=1):
        # Reserve actual initial header/group/item height; don't keep the entire table together.
        table.wrap(self.width, 100000)
        required = min(sum(table._rowHeights[:first_rows]) + 25, 180)
        self.story += [CondPageBreak(required), self.p(title, "section"), table]

    def identity(self, title, fields):
        rows, commands = [], []
        for number, label, value in fields:
            start = len(rows)
            values = value if isinstance(value, list) else [value]
            for index, item in enumerate(values):
                rows.append([self.p(number if index == 0 else "", "center"), self.p(label if index == 0 else ""),
                             self.p(":"), self.p(item)])
            if len(values) > 1:
                for col in (0, 1):
                    commands.append(("SPAN", (col, start), (col, len(rows) - 1)))
                commands.append(("NOSPLIT", (0, start), (-1, len(rows) - 1)))
        self.section(title, self.table(rows, [12 * mm, 50 * mm, 3 * mm, 115 * mm],
                                      commands=commands, split_in_row=True))

    def choices(self, labels, selected):
        return [f"{self.marker(label == selected)} {label}" for label in labels]

    def legal(self, items, answers, *, plkb=False):
        rows, commands, number, subgroup_start = [], [], 0, None
        for item in items:
            sub = plkb and bool(item.get("kelompok"))
            if not sub:
                if subgroup_start is not None:
                    commands += [("SPAN", (0, subgroup_start), (0, len(rows) - 1)),
                                 ("NOSPLIT", (0, subgroup_start), (-1, len(rows) - 1))]
                    subgroup_start = None
                number += 1
            elif subgroup_start is None:
                number += 1
                subgroup_start = len(rows)
                rows.append([self.p(str(number), "center"), self.p(item["kelompok"]), "", ""])
                commands.append(("SPAN", (1, len(rows) - 1), (-1, len(rows) - 1)))
            label = item.get("label_source", item["label"]) if sub else item["label"]
            # An unanswered item (read-only render of a draft) keeps every option unmarked.
            options = [self.p(f"{self.marker(p['kode'] == answers.get(item['kode']))} {p['label']}") for p in item["pilihan"]]
            rows.append([self.p("" if sub else str(number), "center"), self.p(label), *options])
        if subgroup_start is not None:
            commands += [("SPAN", (0, subgroup_start), (0, len(rows) - 1)),
                         ("NOSPLIT", (0, subgroup_start), (-1, len(rows) - 1))]
        self.section("A. ASPEK LEGALITAS", self.table(rows, [12 * mm, 120 * mm, 24 * mm, 24 * mm], commands=commands))

    def aspect(self, aspect, result, answers, letter, *, plkb=False):
        headings = ["No", "Kategori", "Pemantauan", "Bobot" if plkb else "Skor", "Nilai"]
        rows = [[self.p(label, "head") for label in headings]]
        commands, group, number, first_rows, last_start = [], None, 0, 1, 1
        for item in aspect["items"]:
            new_group = item.get("kelompok", "")
            show_group = bool(new_group) and (plkb or aspect["kode"] != "lainnya")
            group_row = None
            if show_group and new_group != group:
                group, number = new_group, 0
                group_row = len(rows)
                rows.append([self.p(group, "bold"), "", "", "", ""])
                commands.append(("SPAN", (0, group_row), (-1, group_row)))
            number += 1
            start = last_start = len(rows)
            # None = unanswered (read-only render of a draft): no option marked and an empty Nilai cell.
            chosen = next((p for p in item["pilihan"] if p["kode"] == answers.get(item["kode"])), None)
            for index, option in enumerate(item["pilihan"]):
                rows.append([self.p(str(number) if index == 0 else "", "center"),
                             self.p(item["label"] if index == 0 else ""),
                             self.p(f": {self.marker(chosen is not None and option['kode'] == chosen['kode'])} {option['label'] or ''}"),
                             self.p(str(option["skor"]), "center"),
                             self.p(str(chosen["skor"]) if index == 0 and chosen is not None else "", "center")])
            end = len(rows) - 1
            for col in (0, 1, 4):
                commands.append(("SPAN", (col, start), (col, end)))
            commands.append(("NOSPLIT", (0, group_row if group_row is not None else start), (-1, end)))
            if first_rows == 1:
                first_rows = len(rows)
        rows.append([self.p(f"Nilai Aspek ({letter})", "right"), "", "", "", self.p(result["nilai"], "head")])
        commands += [("SPAN", (0, len(rows) - 1), (3, len(rows) - 1)),
                     ("NOSPLIT", (0, last_start), (-1, len(rows) - 1))]
        titles = {"sdm": "B. ASPEK SUMBER DAYA MANUSIA", "sarpras": "C. ASPEK SARANA DAN PRASARANA", "lainnya": "D. ASPEK LAINNYA"}
        self.section(titles[aspect["kode"]], self.table(rows, self.columns, header=1, commands=commands), first_rows)

    def recap(self, result):
        rows = [[self.p(x, "head") for x in ("No", "Nilai Aspek", "Total Nilai", "Bobot", "Nilai Akhir")],
                [self.p(x, "center") for x in ("(p)", "(q)", "(r)", "(s)", "(t) = (r) x (s)")]]
        for index, (letter, a) in enumerate(zip("abc", result["aspek"]), 1):
            rows.append([self.p(x, "center") for x in (index, letter, a["nilai"], a["bobot"], a["berbobot"])])
        rows.append([self.p("Total Nilai Akhir", "head"), "", "", "", self.p(result["total"], "head")])
        recap = self.table(rows, self.columns, commands=[("SPAN", (0, 5), (3, 5))])
        # Unfinished result (read-only render of a draft): percentage and category stay blank, never "None%".
        percent = "" if result["persentase"] is None else str(result["persentase"]).replace(".", ",") + "%"
        formula = self.table([[self.p(f"Nilai Kredensial = (Total Nilai Akhir/{result['maksimum']}) * 100%", "head"),
                               self.p(percent, "head")]], [158 * mm, 22 * mm])
        criteria = [[self.p(x, "head") for x in ("No", "NILAI KREDENSIALING", "KRITERIA")]]
        for index, (range_, category) in enumerate((("> 75%", "A"), ("50% - 75%", "B"), ("< 50%", "C")), 1):
            criteria.append([self.p(index, "center"), self.p(range_), self.p(category, "center")])
        box = []
        if result["kategori"] is not None:
            category_row = "ABC".index(result["kategori"]) + 1
            box = [("BOX", (0, category_row), (-1, category_row), 1, colors.black)]
        self.story.append(KeepTogether([Spacer(1, 10), recap, Spacer(1, 8), formula, Spacer(1, 8),
            self.table(criteria, [12 * mm, 50 * mm, 74 * mm], commands=box),
            self.p(f"Kategori Kredensial: {result['kategori'] or ''}", "bold")]))

    def approval(self, identity, date_label):
        # Isian kosong dicetak kosong (tanpa placeholder) agar dapat ditulis tangan; baris tetap memiliki tinggi.
        location = ", ".join(str(x) for x in (identity.get("kota_penilaian", ""), date_label) if x) or " "
        team = identity.get("tim_penilai", "")
        head = identity.get("kepala_kantor", "")
        rows = [[self.p(location, "center"), ""], [self.p("Tim Penilai", "center"), self.p("Menyetujui,", "center")],
                [Spacer(1, 52), Spacer(1, 52)],
                [self.p(f"({team})" if team else " ", "center"), self.p(f"({head})" if head else " ", "center")],
                [self.p(identity.get("jabatan_tim", "") or " ", "center"), self.p("Kepala", "center")]]
        t = Table(rows, colWidths=[90 * mm, 90 * mm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
        self.story.append(KeepTogether([Spacer(1, 10), t]))

    def build(self):
        buf = io.BytesIO()
        # Frame padding is zero: the full 180 mm grid stays inside the 15 mm page margins.
        doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                              topMargin=15 * mm, bottomMargin=15 * mm, title=self.title, author="")
        frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height,
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        doc.addPageTemplates(PageTemplate(id="official-form", frames=frame))
        doc.build(self.story)
        return buf.getvalue()
