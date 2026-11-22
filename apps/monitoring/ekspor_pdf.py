"""Read-only PDF layout for persisted answers, including unfinished forms."""

import json
from textwrap import TextWrapper

from django.core.serializers.json import DjangoJSONEncoder
from django.utils.text import capfirst
from reportlab.lib.units import mm

from apps.aspek_lainnya.models import AspekLainnya
from apps.export_pdf.form_layout import FormLayout
from apps.faskes.faskes_baru import LABEL_JENIS
from apps.kredensial.models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK
from apps.plkb import katalog as plkb
from apps.pratama import katalog as pratama
from apps.sarpras.models import AspekSarpras
from apps.sdm.models import AspekSDM, DokterRekapSIP, DokterTerverifikasi, KandidatDokter

from . import ekspor_data, queries

JUDUL = "SALINAN ISIAN — BELUM DIVERIFIKASI"
MAX_PDF = 4 * ekspor_data.MIB
KOSONG = (None, "", "BELUM_DIJAWAB", [], {})
BAGIAN_RS = (
    ("identitas_plkk", "Identitas PLKK", IdentitasPLKK),
    ("identitas_pemilik", "Identitas Pemilik / Pimpinan", IdentitasPemilik),
    ("aspek_legalitas", "Aspek Legalitas", AspekLegalitas),
    ("aspek_sdm", "Aspek Sumber Daya Manusia", AspekSDM),
    ("aspek_sarpras", "Aspek Sarana dan Prasarana", AspekSarpras),
    ("aspek_lainnya", "Aspek Lainnya", AspekLainnya),
)
DAFTAR_DOKTER = (
    ("kandidat_dokter", "Daftar Dokter Tersimpan", KandidatDokter),
    ("rekap_sip", "Rekap Surat Izin Praktik", DokterRekapSIP),
    ("dokter_terverifikasi", "Riwayat Daftar Dokter Tersimpan", DokterTerverifikasi),
)


def _nilai(value):
    if value in KOSONG:
        return "Belum diisi"
    if isinstance(value, bool):
        return "Ya" if value else "Tidak"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, cls=DjangoJSONEncoder)
    return str(value)


class LayoutSalinan(FormLayout):
    def p(self, value, style="body"):
        # Keep an unambiguous Unicode escape for characters missing from the bundled font.
        value = str(value).replace("\r\n", "\n").replace("\r", "\n")
        visible = "".join(ch if (ord(ch) in self.glyphs and ch.isprintable()) or ch == "\n"
                          else ch.encode("unicode_escape").decode("ascii") for ch in value)
        return super().p(visible, style)

    def isian(self, title, fields):
        rows = [[self.p("Pertanyaan / Bidang", "head"), self.p("Isian Tersimpan", "head")]]
        wrapper = TextWrapper(width=360, expand_tabs=False, replace_whitespace=False,
                              drop_whitespace=False, break_on_hyphens=False)
        for label, answer in fields:
            lines = _nilai(answer).replace("\r\n", "\n").replace("\r", "\n").split("\n")
            chunks = [part for line in lines for part in (wrapper.wrap(line) or [""])]
            # Limit row height before pagination, even for a single large field or many line breaks.
            for i in range(0, len(chunks), 4):
                rows.append([self.p(label if i == 0 else ""), self.p("\n".join(chunks[i:i + 4]))])
        self.section(title, self.table(rows, [67 * mm, 113 * mm], header=1, split_in_row=True), 2)


def _model_rows(model, data):
    for name in ekspor_data.FIELD_ISIAN[model._meta.model_name].split():
        field = model._meta.get_field(name)
        value = data.get(name)
        if value not in KOSONG and field.choices:
            value = dict(field.flatchoices).get(value, value)
        yield capfirst(field.verbose_name), value


def _katalog_rows(items, data):
    for item in items:
        raw = data.get(item["kode"])
        value = next((p["label"] or p["kode"] for p in item.get("pilihan", ()) if p["kode"] == raw), raw)
        yield item["label"], value


def _katalog(layout, catalog, records):
    identity = records.get("identitas") or {}
    answers = records.get("jawaban") or {}
    # Legacy keys remain readable even if their question is absent from today's catalogue.
    for label, data, groups in (
        ("Identitas tambahan tersimpan", identity, [("Identitas", catalog.IDENTITAS), ("Pengesahan", catalog.PENGESAHAN)]),
        ("Jawaban tambahan tersimpan", answers, [("Aspek Legalitas", catalog.LEGALITAS),
                                                 *((a["label"], a["items"]) for a in catalog.ASPEK)]),
    ):
        seen = set()
        if isinstance(data, dict):
            for title, items in groups:
                layout.isian(title, _katalog_rows(items, data))
                seen.update(i["kode"] for i in items)
            extra = [(key, value) for key, value in data.items() if key not in seen]
        else:
            extra = [("Isian tersimpan", data)]
            for title, items in groups:
                layout.isian(title, _katalog_rows(items, {}))
        if extra:
            layout.isian(label, extra)


def render(data):
    m = data["pengajuan"]
    jenis = LABEL_JENIS.get(m.get("jenis_faskes"), m.get("jenis_faskes")) or {
        "RS": "Rumah Sakit", "PRATAMA": "Klinik Pratama", "PLKB": "PLKB",
    }.get(m["formulir"])
    layout = LayoutSalinan(JUDUL)
    layout.isian("Pengajuan", [
        ("Nama faskes / PLKB", m["nama"]), ("Jenis faskes", jenis),
        ("Kategori pengajuan", queries.LABEL_KATEGORI[m["kategori"]]),
        ("Jenis formulir", queries.LABEL_FORMULIR[m["formulir"]]),
        ("Kanwil", m["kanwil"]), ("Kantor Cabang", m["cabang"]), ("ID pengajuan", m["id"]),
        ("Kode faskes", m["kode"]), ("Status saat diekspor", m["status_label"]),
        ("Tanggal pembuatan", m["dibuat"]), ("Periode", m["periode"]), ("Nomor pengajuan", m["nomor"]),
    ])
    if m["formulir"] == "PLKB":
        _katalog(layout, plkb, data["plkb"])
    else:
        if m["formulir"] == "PRATAMA":
            _katalog(layout, pratama, data.get("pratama") or {})
        for key, title, model in BAGIAN_RS:
            if m["formulir"] == "RS" or data.get(key) is not None:
                layout.isian(title, _model_rows(model, data.get(key) or {}))
        for key, title, model in DAFTAR_DOKTER:
            for i, row in enumerate(data.get(key, ()), 1):
                layout.isian(f"{title} {i}", _model_rows(model, row))
    pdf = layout.build()
    if len(pdf) > MAX_PDF:
        raise ekspor_data.BatasEkspor("Batas ukuran PDF salinan terlampaui.")
    return pdf
