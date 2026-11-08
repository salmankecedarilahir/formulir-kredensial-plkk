"""Isian administratif RS; tidak menggambar tanda tangan atau mengubah skor.

Placeholder template "(Nama Kab/Kota, tanggal)", "(Nama Tim Penilai)", "Jabatan", dan "(Nama Kepala Kantor Cabang)"
selalu dihapus dari salinan halaman 4: isian yang diisi dicetak di tempatnya, yang kosong dibiarkan kosong untuk ditulis
tangan. Jabatan resmi "Kepala" tetap tercetak.
"""
from datetime import date
from xml.sax.saxutils import escape
from . import mapping

PLACEHOLDER_SELALU_DIHAPUS = frozenset({"lokasi", "tim", "jabatan", "kepala"})


def kelompok(data):
    result = set()
    if data and (data.get("kota_penilaian") or data.get("tanggal_penilaian")):
        result.add("lokasi")
    if data and (data.get("tim_penilai") or data.get("jabatan_tim")):
        result.update(("tim", "jabatan"))
    if data and data.get("kepala_kantor"):
        result.update(("kepala", "jabatan_kepala"))
    return result


def hapus_placeholder(page, writer, data):
    from pypdf.generic import ContentStream, NameObject
    from .overlay import GenerasiPDFGagal
    targets = PLACEHOLDER_SELALU_DIHAPUS | kelompok(data)
    stream = ContentStream(page.get_contents(), writer)
    current = None
    found = set()
    operations = []
    for args, op in stream.operations:
        if op == b"Tm":
            current = next((key for key in targets if all(abs(float(a)-b)<0.01
                for a,b in zip(args[4:6], mapping.PENGESAHAN_ANCHOR[key]))), None)
        if op in (b"Tj", b"TJ") and current:
            found.add(current)
            continue
        operations.append((args,op))
    if found != targets:
        raise GenerasiPDFGagal("Posisi placeholder pengesahan RS tidak sesuai template resmi.")
    stream.operations = operations
    # The source content stream is shared by template pages; keep their reference intact.
    page[NameObject("/Contents")] = writer._add_object(stream)


def gambar(c, data, peringatan):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from .overlay import bersihkan_teks, GenerasiPDFGagal
    groups = kelompok(data)
    if not groups:
        return
    location = data.get("kota_penilaian", "")
    tanggal = data.get("tanggal_penilaian", "")
    if tanggal:
        d = date.fromisoformat(tanggal)
        bulan = ("Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
                 "September", "Oktober", "November", "Desember")
        location = ", ".join(x for x in (location, f"{d.day} {bulan[d.month-1]} {d.year}") if x)
    tim = data.get("tim_penilai")
    values = {"tim": [f"({tim})" if tim else "", data.get("jabatan_tim") or ""],
              "kepala": [f"({data.get('kepala_kantor')})", "Kepala"],
              "lokasi": [location]}
    for key in ("lokasi", "tim", "kepala"):
        if key not in groups:
            continue
        x, top, width, limit = mapping.PENGESAHAN_KOLOM[key]
        texts = []
        for value in values[key]:
            if not value:  # isian kosong: barisnya dibiarkan kosong (ditulis tangan), urutan baris tetap
                texts.append("&nbsp;")
                continue
            clean, replaced = bersihkan_teks(value, satu_baris=False)
            if replaced:
                peringatan.append(f"Pengesahan {key}: karakter tidak didukung font PDF (perlu review).")
            texts.append(escape(clean).replace("\n", "<br/>"))
        for size in (8, 7.5, 7, 6.5, 6, 5.5):
            style = ParagraphStyle("pengesahan", fontName="Helvetica", fontSize=size, leading=size+1, alignment=1)
            paragraphs = [Paragraph(text, style) for text in texts]
            heights = [p.wrap(width, limit)[1] for p in paragraphs]
            if sum(heights)+3*(len(heights)-1) <= limit:
                break
        else:
            raise GenerasiPDFGagal("Isian pengesahan terlalu panjang untuk blok resmi RS. Perpendek nama/jabatan.")
        y = top
        for paragraph, height in zip(paragraphs, heights):
            y -= height
            paragraph.drawOn(c, x, y)
            y -= 3
