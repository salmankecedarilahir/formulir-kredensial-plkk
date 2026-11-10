"""Filled official PLKB form, read-only from the existing backend result."""
from apps.export_pdf.form_layout import FormLayout, tanggal_panjang
from . import katalog, services
from .forms import FormulirPLKBForm


class PdfBelumLengkap(Exception):
    pass


def bangun_pdf(record):
    context = services.hasil(record)
    form = FormulirPLKBForm({**record.identitas, **record.jawaban, "revisi": record.revisi}, record=record, lengkap=True)
    if not record.selesai or not context["hasil"]["lengkap"] or not form.is_valid():
        raise PdfBelumLengkap
    layout = FormLayout("Formulir Penilaian Kredensial PLKB")
    ident = record.identitas
    fields = [(1, "Nama", record.nama)]
    for number, (label, value) in enumerate(context["identitas"], 2):
        if number == 7:
            value = layout.choices(katalog.KEPEMILIKAN, value)
        fields.append((number, label, value))
    layout.identity("Identitas PLKB", fields)
    layout.identity("Identitas Pemilik", [(n, label, value) for n, (label, value) in enumerate(context["pemilik"], 1)])
    layout.legal(katalog.LEGALITAS, record.jawaban, plkb=True)
    for aspect, result, letter in zip(katalog.ASPEK, context["hasil"]["aspek"], "abc"):
        layout.aspect(aspect, result, record.jawaban, letter, plkb=True)
    layout.recap(context["hasil"])
    layout.approval(ident, tanggal_panjang(ident.get("tanggal_penilaian", "")))
    return layout.build()
