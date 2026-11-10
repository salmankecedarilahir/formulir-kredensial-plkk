"""Audit lintas formulir dengan data sintetis, HTTP simpan/reopen dan PDF nyata."""
import io
import re
from django.test import TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader
from apps.export_pdf.tests.base import ExportTestBase, TEMPLATE, render_area, teks_area
from apps.kredensial.tests.base import IDENTITAS_LENGKAP
from apps.kredensial.models import IdentitasPLKK
from apps.plkb.tests.test_workflow import PlkbBase
from apps.pratama.tests.test_pdf import IDENTITAS

ROLES = ["Penata Madya Pelayanan.", "Account Representative.", "Petugas Pelayanan.",
         "Koordinator Pelayanan, Verifikasi / Evaluasi - Kantor Cabang (Pelaksana Harian). " * 3]
ROLES = [role.strip() for role in ROLES]
ROLES.append(("Pelayanan " * 30)[:248] + " (Uji).")
APPROVAL = dict(tim_penilai="Rina Uji, S.E. (Tim/A)", kepala_kantor="Budi Uji - Kepala (KC)",
                kota_penilaian="Kota Sintetis", tanggal_penilaian="2026-10-30")

def compact(text):
    return re.sub(r"\s+", "", text)

def assert_pdf(test, content, role):
    reader = PdfReader(io.BytesIO(content))
    text = compact(" ".join(p.extract_text() for p in reader.pages))
    for value in (APPROVAL["tim_penilai"], APPROVAL["kepala_kantor"], role):
        test.assertIn(compact(value), text)
    test.assertNotIn(compact("(Nama Tim Penilai)"), text)
    # Tanggal pengesahan dicetak panjang di semua formulir (audit 8 Nov 2026: PLKB sempat mencetak "2026-10-30").
    test.assertIn(compact("Kota Sintetis, 30 Oktober 2026"), text)
    test.assertNotIn("2026-10-30", text)
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(content) as doc:
        signature_found = False
        for index in range(min(4,len(doc))):
            tp=doc[index].get_textpage()
            raw=tp.get_text_range()
            if "Tim Penilai" not in raw or "(Rina Uji" not in raw:
                continue
            header=tp.get_charbox(raw.index("Tim Penilai"))
            name=tp.get_charbox(raw.index("(Rina Uji"))
            bottom,top=name[3]+2,header[1]-2
            test.assertGreater(top-bottom,40)
            pixels=render_area(content,index+1,(80,bottom+10,510,top-10))
            test.assertTrue(all(value==255 for value in pixels), "Ruang tanda tangan harus kosong")
            signature_found=True
        test.assertTrue(signature_found)
    return reader

class RumahSakitPengesahanTests(ExportTestBase):
    def test_save_reopen_review_export_without_score_or_signature_changes(self):
        self.lengkapi()
        baseline=self.export()
        baseline_content=self.path_file(baseline.file).read_bytes()
        before = baseline.snapshot["nilai"]
        for role in ROLES:
            payload = {**IDENTITAS_LENGKAP, **{f"plkk-{k}":v for k,v in {**APPROVAL,"jabatan_tim":role}.items()}, "aksi":"simpan_draft"}
            url=reverse("kredensial:identitas", args=[self.kredensial.pk])
            self.assertEqual(self.client.post(url,payload).status_code,302)
            response=self.client.get(url)
            for key,value in {**APPROVAL,"jabatan_tim":role}.items():
                self.assertEqual(str(response.context["form_plkk"][key].value()),value)
            export=self.export()
            self.assertEqual(export.snapshot["nilai"],before)
            self.assertEqual(export.snapshot["pengesahan"]["jabatan_tim"],role)
            content=self.path_file(export.file).read_bytes()
            assert_pdf(self,content,role)
            for page in range(1,4):
                self.assertEqual(render_area(content,page,(72,60,524,780)),render_area(baseline_content,page,(72,60,524,780)))
            self.assertEqual(render_area(content,4,(72,240,524,780)),render_area(baseline_content,4,(72,240,524,780)))
            self.assertEqual(render_area(content,4,(72,158,524,198)),render_area(TEMPLATE.read_bytes(),4,(72,158,524,198)))
            self.assertFalse(export.pdf_bertanda_tangan.exists())
            self.assertIn(compact(role),compact(teks_area(content,4,(72,55,260,153))))

    def test_invalid_other_field_keeps_input_and_empty_fields_are_optional(self):
        url=reverse("kredensial:identitas",args=[self.kredensial.pk])
        response=self.client.post(url,{"aksi":"simpan_draft","plkk-email":"invalid","plkk-jabatan_tim":ROLES[-1]})
        self.assertEqual(response.context["form_plkk"]["jabatan_tim"].value(),ROLES[-1])
        self.assertTrue(response.context["form_plkk"].errors)
        self.assertEqual(self.client.post(url,{"aksi":"simpan_draft"}).status_code,302)
        model=IdentitasPLKK.objects.get(kredensial=self.kredensial)
        self.assertEqual(model.jabatan_tim,"")
        self.assertIsNone(model.tanggal_penilaian)

@override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, KREDENSIAL_PER_BROWSER_AKTIF=False)
class PratamaPengesahanTests(TestCase):
    def setUp(self):
        from apps.pratama.tests.test_pratama import dokumen_lengkap
        dokumen_lengkap(self)

    def test_all_four_types_save_reopen_and_pdf(self):
        from apps.faskes.models import Wilayah,KantorCabang,Faskes
        from apps.kredensial.services import buat_kredensial
        from apps.pratama import katalog
        from apps.pratama.tests.test_pratama import jawaban_max
        w=Wilayah.objects.create(nama="KANWIL UJI")
        office=KantorCabang.objects.create(wilayah=w,nama="KC UJI")
        for index,kind in enumerate(katalog.JENIS):
            f=Faskes.objects.create(wilayah=w,kantor=office,kode_faskes=f"UJI{index}",nama_faskes=f"Uji {kind}",jenis_faskes=kind)
            k=buat_kredensial(faskes=f,periode=2027)
            url=reverse("pratama:formulir",args=[k.pk])
            for role in ROLES:
                k.refresh_from_db()
                payload={**IDENTITAS,**APPROVAL,"jabatan_tim":role,"revisi":k.pratama.revisi,"aksi":"draft"}
                self.assertEqual(self.client.post(url,payload).status_code,302)
                response=self.client.get(url)
                self.assertEqual(response.context["form"]["jabatan_tim"].value(),role)
                self.assertEqual(response.context["form"]["tim_penilai"].value(),APPROVAL["tim_penilai"])
                k.refresh_from_db()
                payload.update({**jawaban_max(), **{i["kode"]:"YA" for i in katalog.LEGALITAS}, "revisi":k.pratama.revisi,"aksi":"selesai"})
                self.assertEqual(self.client.post(url,payload).status_code,302)
                self.assertEqual(self.client.get(reverse("pratama:hasil",args=[k.pk])).context["hasil"]["total"],140)
                response=self.client.get(reverse("pratama:pdf",args=[k.pk]))
                assert_pdf(self,response.content,role)
            response=self.client.post(url,{**payload,"email":"invalid"})
            self.assertEqual(response.context["form"]["jabatan_tim"].value(),ROLES[-1])

class PlkbPengesahanTests(PlkbBase):
    def test_save_reopen_result_pdf_and_validation(self):
        record=self.draft()
        url=reverse("plkb:formulir",args=[record.pk])
        for role in ROLES:
            record.refresh_from_db()
            data={**self.complete(record),**APPROVAL,"jabatan_tim":role,"aksi":"draft"}
            self.assertEqual(self.client.post(url,data).status_code,302)
            response=self.client.get(url)
            self.assertEqual(response.context["form"]["jabatan_tim"].value(),role)
            record.refresh_from_db()
            data.update(aksi="selesai",revisi=record.revisi)
            self.assertEqual(self.client.post(url,data).status_code,302)
            self.assertEqual(self.client.get(reverse("plkb:hasil",args=[record.pk])).context["hasil"]["total"],242)
            assert_pdf(self,self.client.get(reverse("plkb:pdf",args=[record.pk])).content,role)
        response=self.client.post(url,{**data,"email":"invalid"})
        self.assertEqual(response.context["form"]["jabatan_tim"].value(),ROLES[-1])
