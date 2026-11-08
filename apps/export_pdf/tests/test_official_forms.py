"""Contract of the final official forms, checked against the actual PDF text layer."""
import io
import re

from django.test import TestCase, override_settings
from pypdf import PdfReader

from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial.services import buat_kredensial
from apps.plkb import katalog as plkb, pdf as plkb_pdf
from apps.plkb.models import KredensialPLKB
from apps.pratama import katalog as pratama, pdf as pratama_pdf
from apps.pratama.models import FormulirPratama
from apps.pratama.tests.test_pdf import IDENTITAS
from apps.pratama.tests.test_pratama import dokumen_lengkap


def compact(text):
    return re.sub(r"\s+", "", text)


def pdf_text(content):
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(content)).pages)


@override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, AUTH_WAJIB=False)
class OfficialFormsTests(TestCase):
    def setUp(self):
        dokumen_lengkap(self)  # legalitas Ya tanpa upload; aturan dokumen Pratama diuji di apps/pratama/tests/test_dokumen.py
        self.w = Wilayah.objects.create(nama="KANWIL-NOT-FOR-PDF")
        self.office = KantorCabang.objects.create(wilayah=self.w, nama="OFFICE-NOT-FOR-PDF")

    def records(self, option_index=0, identity=None):
        identity = dict(IDENTITAS) if identity is None else identity
        f = Faskes.objects.create(wilayah=self.w, kantor=self.office, kode_faskes=f"PRIVATE-CODE-{option_index}",
                                  nama_faskes=f"KLINIK SINTETIS {option_index}", jenis_faskes="KLINIK")
        k = buat_kredensial(faskes=f, periode=2026)
        answers = {}
        for cat in (pratama, plkb):
            answers[cat.__name__] = {i["kode"]: i["pilihan"][option_index % len(i["pilihan"])]["kode"]
                                     for i in (*cat.LEGALITAS, *cat.ITEM_SKOR)}
        FormulirPratama.objects.filter(kredensial=k).update(identitas=identity, jawaban=answers[pratama.__name__], selesai=True)
        k.refresh_from_db()
        p = KredensialPLKB.objects.create(wilayah=self.w, kantor=self.office, nama=f"PLKB SINTETIS {option_index}",
                                         periode=2026, identitas=identity, jawaban=answers[plkb.__name__], selesai=True)
        return ((pratama, k.pratama, lambda: pratama_pdf.bangun_pdf(k)),
                (plkb, p, lambda: plkb_pdf.bangun_pdf(p)))

    def test_official_header_without_administration_and_all_options(self):
        for cat, record, generate in self.records():
            with self.subTest(form=cat.__name__):
                text = pdf_text(generate())
                for forbidden in (self.w.nama, self.office.nama, "PRIVATE-CODE", "Periode", "Kanwil", "Kode Faskes", "BPJS Ketenagakerjaan\nFormulir"):
                    self.assertNotIn(forbidden, text)
                title = "Formulir Kredensialing PLKK Pratama" if cat is pratama else "Formulir Penilaian Kredensial PLKB"
                self.assertTrue(re.match(re.escape(title) + r"\s+Identitas PLK[K B]+", text), text[:200])
                self.assertIn("Skor" if cat is pratama else "Bobot", text)
                self.assertIn("Nilai", text)
                for item in cat.ITEM_SKOR:
                    label = compact(item["label"])
                    section = compact(text).split(label, 1)[1]
                    selected = next(p for p in item["pilihan"] if p["kode"] == record.jawaban[item["kode"]])
                    for p in item["pilihan"]:
                        marker = "(•)" if p is selected else "( )"
                        needle = compact(marker + (p["label"] or "") + str(p["skor"]))
                        self.assertIn(needle, section, (item["kode"], p["kode"]))
                self.assertEqual(text.count("(•)"), len(cat.ITEM_SKOR) + len(cat.LEGALITAS) + (2 if cat is pratama else 1))

    def test_every_alternative_can_be_selected_without_database_writes(self):
        from .official_pdf_checks import generate_and_read_cells, verify_data_to_pdf
        from apps.pratama.scoring import hitung as p_hitung
        from apps.plkb.scoring import hitung as b_hitung
        for index in range(4):
            for cat, record, generate in self.records(index):
                before = type(record).objects.values().get(pk=record.pk)
                content, tables = generate_and_read_cells(generate)
                result = (p_hitung if cat is pratama else b_hitung)(record.jawaban)
                verify_data_to_pdf(tables, cat, record.jawaban, result)
                text = pdf_text(content)
                for item in (*cat.LEGALITAS, *cat.ITEM_SKOR):
                    selected = next(p for p in item["pilihan"] if p["kode"] == record.jawaban[item["kode"]])
                    self.assertIn(compact("(•)" + (selected["label"] or "")), compact(text))
                self.assertEqual(before, type(record).objects.values().get(pk=record.pk))

    def test_empty_approval_fields_keep_form_labels_without_invented_data(self):
        identity = {**IDENTITAS, **{k: "" for k in ("kota_penilaian", "tanggal_penilaian", "tim_penilai", "jabatan_tim", "kepala_kantor")}}
        for cat, record, generate in self.records(identity=identity):
            text = pdf_text(generate())
            for label in ("Tim Penilai", "Menyetujui,", "Kepala"):
                self.assertIn(label, text)
            # Isian kosong dibiarkan kosong (ditulis tangan): tidak ada placeholder nama.
            for placeholder in ("(Nama Tim Penilai)", "(Nama Kepala Kantor Cabang)"):
                self.assertNotIn(placeholder, text)
            self.assertNotIn("Tim Sintetis", text)
            self.assertNotIn("Kepala Sintetis", text)
            self.assertNotIn("Jabatan:", text)
            self.assertNotIn("Sumber:", text)
            self.assertNotIn("Versi katalog", text)

    def test_filled_approval_replaces_the_source_name_placeholders(self):
        for cat, record, generate in self.records():
            with self.subTest(form=cat.__name__):
                text = pdf_text(generate())
                self.assertIn("(Tim Sintetis)", text)
                self.assertIn("(Kepala Sintetis)", text)
                self.assertNotIn("(Nama Tim Penilai)", text)
                self.assertNotIn("(Nama Kepala Kantor Cabang)", text)
