"""Independent PDFium checks of the actual drawn table cells (including spans).

ReportLab instrumentation supplies only page/rectangle geometry; expectations
come from the catalogue and values are read back from the final PDF, not from
the flowable's text. Useful in both regression tests and the scratch audit.
"""
import re
from unittest.mock import patch

import pypdfium2 as pdfium
from reportlab.platypus import Table


def compact(value):
    return re.sub(r"\s+", "", str(value))


def generate_and_read_cells(generate):
    geometry = []
    original = Table.draw

    def draw(table):
        x0, y0 = table.canv.absolutePosition(0, 0)
        rects = {}
        for row in range(len(table._rowHeights)):
            for col in range(len(table._colWidths)):
                if hasattr(table, "_spanRects"):
                    rect = table._spanRects.get((col, row))
                else:
                    rect = (table._colpositions[col], table._rowpositions[row + 1], table._colWidths[col], table._rowHeights[row])
                if rect is not None:
                    x, y, w, h = rect
                    rects[col, row] = (x0 + x, y0 + y, x0 + x + w, y0 + y + h)
        geometry.append((table.canv.getPageNumber() - 1, rects))
        return original(table)

    with patch.object(Table, "draw", draw):
        content = generate()
    tables = []
    with pdfium.PdfDocument(content) as doc:
        for page_number, rects in geometry:
            page = doc[page_number]
            text = page.get_textpage()
            cells = {}
            for key, (left, bottom, right, top) in rects.items():
                assert left >= 42 and bottom >= 42 and right <= 554 and top <= 801, (page_number, key, rects[key])
                cells[key] = text.get_text_bounded(left + .8, bottom + .8, right - .8, top - .8)
            tables.append(dict(page=page_number + 1, cells=cells, rects=rects))
            text.close()
            page.close()
    return content, tables


def verify_data_to_pdf(tables, catalogue, answers, result):
    """Return a code-addressed evidence ledger; fail on any missing/misplaced cell."""
    scored, legal, recaps, formula = {}, {}, [], []
    for table in tables:
        cells = table["cells"]
        if compact(cells.get((2, 0), "")) == "Pemantauan":
            for (col, row), text in cells.items():
                if col != 1:
                    continue
                matches = [i for i in catalogue.ITEM_SKOR if compact(i["label"]) == compact(text)]
                if not matches:
                    continue
                item = matches[0]
                code = item["kode"]
                assert code not in scored, ("Duplicated indicator", code)
                selected = next(p for p in item["pilihan"] if p["kode"] == answers[code])
                number = compact(cells[0, row])
                expected_number = next(n for a in catalogue.ASPEK for n, i in numbered(a) if i["kode"] == code)
                assert number == str(expected_number), (code, number, expected_number)
                assert compact(cells[4, row]) == str(selected["skor"]), (code, "Nilai", cells[4, row])
                alternatives = []
                for index, option in enumerate(item["pilihan"]):
                    actual_label = compact(cells[2, row + index])
                    actual_score = compact(cells[3, row + index])
                    marker = "(•)" if option["kode"] == selected["kode"] else "( )"
                    assert actual_label == compact(": " + marker + (option["label"] or "")), (code, option, actual_label)
                    assert actual_score == str(option["skor"]), (code, option, actual_score)
                    alternatives.append(dict(code=option["kode"], label=option["label"], score=option["skor"],
                                             selected=option["kode"] == selected["kode"], pdf_text=cells[2, row + index],
                                             pdf_score=cells[3, row + index]))
                scored[code] = dict(number=number, label=text, selected=selected["kode"], value=cells[4, row],
                                    page=table["page"], alternatives=alternatives)
        elif compact(cells.get((1, 0), "")) == "NilaiAspek":
            for row, aspect in enumerate(result["aspek"], 2):
                actual = [compact(cells[col, row]) for col in range(5)]
                expected = [str(row - 1), "abc"[row - 2], str(aspect["nilai"]), str(aspect["bobot"]), str(aspect["berbobot"])]
                assert actual == expected, ("Recap", actual, expected)
                recaps.append(actual)
            assert compact(cells[4, 5]) == str(result["total"])
        elif compact(cells.get((0, 0), "")).startswith("NilaiKredensial="):
            assert f"/{result['maksimum']}" in compact(cells[0, 0])
            assert compact(cells[1, 0]) == str(result["persentase"]).replace(".", ",") + "%"
            formula.append(dict(formula=cells[0, 0], percentage=cells[1, 0]))
        # Legal tables have four columns, separate Ya/Tidak columns, and no scores.
        if any(col == 4 for col, row in cells):
            continue
        for (col, row), text in cells.items():
            if col != 1:
                continue
            matches = [i for i in catalogue.LEGALITAS if compact(text) == compact(i.get("label_source", i["label"]))]
            for item in matches:
                code = item["kode"]
                assert code not in legal
                label_rect = table["rects"][1, row]
                middle = (label_rect[1] + label_rect[3]) / 2
                parent = [value for (c, r), value in cells.items() if c == 0
                          and table["rects"][c, r][1] <= middle <= table["rects"][c, r][3]]
                number, group = 0, None
                for entry in catalogue.LEGALITAS:
                    subgroup = entry.get("kelompok", "")
                    if not subgroup or subgroup != group:
                        number += 1
                    group = subgroup
                    if entry["kode"] == code:
                        break
                assert len(parent) == 1 and compact(parent[0]) == str(number), (code, parent, number)
                options = []
                for n, p in enumerate(item["pilihan"], 2):
                    marker = "(•)" if p["kode"] == answers[code] else "( )"
                    assert compact(cells[n, row]) == compact(marker + p["label"]), (code, cells[n, row])
                    options.append(dict(code=p["kode"], label=p["label"], selected=p["kode"] == answers[code], pdf_text=cells[n, row]))
                legal[code] = dict(number=number, label=text, alternatives=options, page=table["page"])
    assert set(scored) == {i["kode"] for i in catalogue.ITEM_SKOR}, ("Missing indicators", set(scored))
    assert set(legal) == {i["kode"] for i in catalogue.LEGALITAS}, ("Missing legal items", set(legal))
    assert len(recaps) == 3 and len(formula) == 1
    return dict(scored=scored, legal=legal, recap=recaps, formula=formula[0], total=result["total"],
                maximum=result["maksimum"], category=result["kategori"])


def numbered(aspect):
    group, number = None, 0
    for item in aspect["items"]:
        if item.get("kelompok", "") != group:
            group, number = item.get("kelompok", ""), 0
        number += 1
        yield number, item
