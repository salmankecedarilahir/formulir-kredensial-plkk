import io
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader

from apps.faskes.models import Faskes, KantorCabang, NAMA_WILAYAH_DEMO, Wilayah
from apps.kredensial.models import Kredensial
from apps.plkb import katalog
from apps.plkb.models import KredensialPLKB
from .test_scoring import answers


@override_settings(PLKB_AKTIF=True, AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True)
class PlkbBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = Wilayah.objects.create(nama="KANWIL SINTETIS")
        cls.other = Wilayah.objects.create(nama="KANWIL LAIN SINTETIS")
        cls.demo = Wilayah.objects.create(nama=NAMA_WILAYAH_DEMO)
        cls.k = KantorCabang.objects.create(wilayah=cls.w, nama="KANTOR SINTETIS")
        cls.k_other = KantorCabang.objects.create(wilayah=cls.other, nama="KANTOR LAIN")
        cls.k_demo = KantorCabang.objects.create(wilayah=cls.demo, nama="KANTOR DEMO")
        cls.url = reverse("plkb:baru")

    def create(self, client=None, **changes):
        data = dict(wilayah=self.w.pk, kantor=self.k.pk, nama="PLKB Latihan Sintetis", periode=2027)
        return (client or self.client).post(self.url, {**data, **changes})

    def draft(self):
        self.assertEqual(self.create().status_code, 302)
        return KredensialPLKB.objects.get()

    def complete(self, record):
        data = {**answers(), "revisi": record.revisi, "aksi": "selesai"}
        for item in katalog.IDENTITAS:
            data[item["kode"]] = {"email": "sintetis@example.test", "kepemilikan": "Swasta"}.get(item["tipe"], "123 Sintetis")
        data.update(kota_penilaian="Kota Sintetis", tanggal_penilaian="2026-10-28", tim_penilai="Tim Sintetis",
                    jabatan_tim="Penilai", kepala_kantor="Kepala Sintetis")
        return data


class CreationTests(PlkbBase):
    def test_nav_order_and_manual_creation_fields(self):
        response = self.client.get(self.url)
        text = response.content.decode()
        self.assertLess(text.index(">Dashboard</a>"), text.index(">Buat Kredensial Baru</a>"))
        self.assertLess(text.index(">Buat Kredensial Baru</a>"), text.index(">Formulir PLKB</a>"))
        self.assertEqual(set(response.context["form"].fields), {"wilayah", "kantor", "nama", "periode"})
        self.assertEqual(response.context["form"]["periode"].value(), 2027)
        self.assertContains(response, 'name="periode"')
        self.assertContains(response, "readonly")
        self.assertNotContains(response, NAMA_WILAYAH_DEMO)
        self.assertNotContains(response, 'name="faskes"')
        self.assertNotContains(response, 'name="kode_faskes"')
        self.assertNotContains(response, 'name="jenis_formulir"')

    def test_api_and_server_filter_offices(self):
        r = self.client.get(reverse("plkb:api_kantor"), {"wilayah": self.w.pk})
        self.assertEqual(r.json(), {"results": [{"id": self.k.pk, "nama": self.k.nama}]})
        r = self.client.get(self.url, {"wilayah": self.w.pk})
        self.assertEqual(list(r.context["form"].fields["kantor"].queryset), [self.k])
        self.assertEqual(self.client.get(reverse("plkb:api_kantor"), {"wilayah": self.demo.pk}).json(), {"results": []})
        self.assertEqual(self.client.get(reverse("plkb:api_kantor"), {"wilayah": "-1"}).status_code, 400)

    def test_create_direct_plkb_no_master_mutation(self):
        before = (Wilayah.objects.count(), KantorCabang.objects.count(), Faskes.objects.count(), Kredensial.objects.count())
        record = self.draft()
        self.assertIsInstance(record.pk, uuid.UUID)
        self.assertEqual((record.nama, record.wilayah_snapshot, record.kantor_snapshot, record.periode),
                         ("PLKB Latihan Sintetis", self.w.nama, self.k.nama, 2027))
        self.assertTrue(record.pemilik_browser)
        self.assertEqual(len(record.pemilik_browser), 64)
        self.assertContains(self.client.get(reverse("plkb:formulir", args=[record.pk])), "Formulir Penilaian Kredensial PLKB")
        self.assertEqual(before, (Wilayah.objects.count(), KantorCabang.objects.count(), Faskes.objects.count(), Kredensial.objects.count()))

    def test_invalid_relationship_name_period(self):
        for change in ({"wilayah": self.demo.pk, "kantor": self.k_demo.pk}, {"kantor": self.k_other.pk},
                       {"wilayah": "bad"}, {"kantor": "99999999999999999999999999"},
                       {"nama": ""}, {"nama": "<script>bad</script>"}, {"nama": "a"}, {"nama": "a" * 256},
                       {"nama": "PLKB\x00Bad"}, {"nama": "PLKB\nBad"}, {"nama": "PLKB\u202eBad"},
                       {"periode": 1999}, {"periode": 2026}, {"periode": 2028}, {"periode": 2101}, {"periode": "invalid"}):
            with self.subTest(change=change):
                r = self.create(**change)
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.context["form"].errors)
                self.assertFalse(KredensialPLKB.objects.exists())

    def test_resubmission_is_normalized_new_record_and_never_shares_other_browser_data(self):
        record = self.draft()
        self.client.post(reverse("plkb:formulir", args=[record.pk]), {"revisi": 0, "aksi": "draft", "alamat": "Alamat milik A"})
        record.refresh_from_db()
        sebelum = KredensialPLKB.objects.filter(pk=record.pk).values().get()
        other = Client()
        for nomor, client in ((2, self.client), (3, other)):
            r = self.create(client=client, nama="  ｐｌｋｂ   LATIHAN sintetis  ")
            self.assertEqual(r.status_code, 302)
            baru = KredensialPLKB.objects.get(nomor_pengajuan=nomor)
            self.assertRedirects(r, reverse("plkb:formulir", args=[baru.pk]), fetch_redirect_response=False)
            self.assertEqual((baru.nama_kunci, baru.periode, baru.revisi, baru.jawaban, baru.identitas),
                             (record.nama_kunci, 2027, 0, {}, {}))
            halaman = client.get(r.url)
            self.assertContains(halaman, f"pengajuan ke-{nomor}")
            self.assertNotContains(halaman, str(record.pk))
            self.assertNotContains(halaman, "Alamat milik A")
        self.assertEqual(KredensialPLKB.objects.filter(pk=record.pk).values().get(), sebelum)
        # Browser lain tidak dapat membuka pengajuan A; A tidak dapat membuka milik browser lain.
        lain = KredensialPLKB.objects.get(nomor_pengajuan=3)
        for route in ("formulir", "hasil", "pdf"):
            self.assertEqual(other.get(reverse(f"plkb:{route}", args=[record.pk])).status_code, 404)
            self.assertEqual(self.client.get(reverse(f"plkb:{route}", args=[lain.pk])).status_code, 404)
        self.assertEqual(self.create(nama="PLKB Periode Berikutnya", periode=2028).status_code, 200)
        self.assertEqual(self.create(wilayah=self.other.pk, kantor=self.k_other.pk).status_code, 302)
        self.assertEqual(KredensialPLKB.objects.get(kantor=self.k_other).nomor_pengajuan, 1)

    def test_database_constraint_prevents_duplicate_number(self):
        record = self.draft()
        with self.assertRaises(IntegrityError), transaction.atomic():
            KredensialPLKB.objects.create(wilayah=self.w, kantor=self.k, nama=record.nama, nomor_pengajuan=1,
                                         periode=record.periode, wilayah_snapshot=self.w.nama, kantor_snapshot=self.k.nama)
        with self.assertRaises(IntegrityError), transaction.atomic():
            KredensialPLKB.objects.create(wilayah=self.w, kantor=self.k, nama=record.nama, nomor_pengajuan=0,
                                         periode=record.periode, wilayah_snapshot=self.w.nama, kantor_snapshot=self.k.nama)

    def test_csrf_and_methods(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url, {}).status_code, 403)
        self.assertEqual(self.client.post(reverse("plkb:api_kantor"), {}).status_code, 405)


class WorkflowTests(PlkbBase):
    def test_all_pdf_pages_are_monochrome(self):
        from apps.export_pdf.tests.design_checks import assert_monochrome
        record = self.draft()
        self.client.post(reverse("plkb:formulir", args=[record.pk]), self.complete(record))
        response = self.client.get(reverse("plkb:pdf", args=[record.pk]))
        self.assertEqual(response.status_code, 200)
        assert_monochrome(self, response.content)

    def test_multipage_address_preserves_text_and_signatures_together(self):
        record = self.draft()
        data = {**self.complete(record), "alamat": "\n".join(f"Lokasi{n:03d} Sintetis" for n in range(95))}
        response = self.client.post(reverse("plkb:formulir", args=[record.pk]), data)
        self.assertEqual(response.status_code, 302)
        before = KredensialPLKB.objects.values().get(pk=record.pk)
        response = self.client.get(reverse("plkb:pdf", args=[record.pk]))
        self.assertEqual(response.status_code, 200)
        pages = [p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages]
        for n in range(95):
            self.assertIn(f"Lokasi{n:03d}", " ".join(pages))
        signatures = [text for text in pages if "Menyetujui," in text]
        self.assertEqual(len(signatures), 1)
        for part in ("Tim Sintetis", "Kepala Sintetis", "Penilai", "Kepala"):
            self.assertIn(part, signatures[0])
        self.assertEqual(before, KredensialPLKB.objects.values().get(pk=record.pk))

    def test_long_signatory_names_keep_official_captions_together(self):
        from apps.pratama.tests.test_pdf import IDENTITAS
        record = self.draft()
        data = {**self.complete(record), **IDENTITAS,
                "alamat": " ".join(f"Lokasi{n:02d} & <b>Sintetis</b> é ñ —" for n in range(32)),
                "tim_penilai": "Tim Penilai Sintetis " * 10, "kepala_kantor": "Kepala Sintetis " * 12}
        self.assertEqual(self.client.post(reverse("plkb:formulir", args=[record.pk]), data).status_code, 302)
        response = self.client.get(reverse("plkb:pdf", args=[record.pk]))
        self.assertEqual(response.status_code, 200)
        pages = [p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages]
        signatures = next(text for text in pages if "Menyetujui," in text)
        self.assertIn("Kepala Sintetis", signatures)
        self.assertIn("Ketua Tim", signatures)
        self.assertNotIn("Versi katalog", " ".join(pages))

    def test_categories_and_percentage_match_pdf_for_low_mid_high_answers(self):
        # Dynamic programming selects genuine source choices for each target, never a client-supplied score.
        possibilities = {0: {}}
        for aspect in katalog.ASPEK:
            for item in aspect["items"]:
                next_values = {}
                for total, chosen in possibilities.items():
                    for option in item["pilihan"]:
                        next_values[total + option["skor"] * aspect["bobot"]] = {**chosen, item["kode"]: option["kode"]}
                possibilities = next_values
        for total, category in ((14, "C"), (121, "B"), (242, "A")):
            with self.subTest(total=total):
                name = f"PLKB Kategori Sintetis {total}"
                self.assertEqual(self.create(nama=name).status_code, 302)
                record = KredensialPLKB.objects.get(nama=name)
                data = {**self.complete(record), **possibilities[total]}
                self.client.post(reverse("plkb:formulir", args=[record.pk]), data)
                result = self.client.get(reverse("plkb:hasil", args=[record.pk]))
                self.assertEqual((result.context["hasil"]["total"], result.context["hasil"]["kategori"]), (total, category))
                pdf = self.client.get(reverse("plkb:pdf", args=[record.pk]))
                text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
                self.assertIn(f"Kategori Kredensial: {category}", text)
                self.assertIn(str(result.context["hasil"]["persentase"]).replace(".", ",") + "%", text)

    def test_save_reopen_finish_and_identical_pdf_result(self):
        record = self.draft()
        url = reverse("plkb:formulir", args=[record.pk])
        self.assertEqual(self.client.post(url, {"revisi": 0, "aksi": "draft", "alamat": "Alamat Sintetis", "B35": "C36"}).status_code, 302)
        record.refresh_from_db()
        self.assertEqual((record.identitas["alamat"], record.jawaban["B35"], record.revisi, record.selesai),
                         ("Alamat Sintetis", "C36", 1, False))
        r = self.client.get(url)
        self.assertEqual(r.context["form"]["B35"].value(), "C36")
        self.assertContains(r, "Alamat Sintetis")
        data = self.complete(record)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        record.refresh_from_db()
        self.assertTrue(record.selesai)
        result = self.client.get(reverse("plkb:hasil", args=[record.pk]))
        self.assertEqual(result.context["hasil"]["total"], 242)
        self.assertContains(result, record.nama)
        self.assertContains(result, "<h2>Identitas Pemilik</h2>", html=True)
        pdf = self.client.get(reverse("plkb:pdf", args=[record.pk]))
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
        for part in (record.nama, "242", "100,00%", "Kategori Kredensial: A", "Tim Sintetis", "Kepala Sintetis"):
            self.assertIn(part, text)
        for item in katalog.ITEM_SKOR:
            self.assertIn(item["label"], text.replace("\n", " "))

    def test_partial_no_final_score_or_pdf_and_required_complete(self):
        record = self.draft()
        result_url = reverse("plkb:hasil", args=[record.pk])
        self.assertIsNone(self.client.get(result_url).context["hasil"]["kategori"])
        self.assertRedirects(self.client.get(reverse("plkb:pdf", args=[record.pk])), result_url)
        r = self.client.post(reverse("plkb:formulir", args=[record.pk]), {"aksi": "selesai", "revisi": 0})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["form"].errors)
        record.refresh_from_db()
        self.assertFalse(record.selesai)

    def test_no_scores_on_input_form_and_tampering_rejected(self):
        record = self.draft()
        url = reverse("plkb:formulir", args=[record.pk])
        r = self.client.get(url)
        for hidden in ("Bobot", "Nilai Akhir", "/242", "data-skor", 'name="skor"'):
            self.assertNotContains(r, hidden)
        data = self.complete(record)
        data.update(B35="6", skor="242")
        self.assertTrue(self.client.post(url, data).context["form"].errors)
        record.refresh_from_db()
        self.assertEqual(record.revisi, 0)

    def test_stale_tab_cannot_overwrite_and_identity_is_immutable(self):
        record = self.draft()
        url = reverse("plkb:formulir", args=[record.pk])
        self.client.post(url, {"aksi": "draft", "revisi": 0, "alamat": "Versi Baru"})
        r = self.client.post(url, {"aksi": "draft", "revisi": 0, "alamat": "Versi Lama"})
        self.assertEqual(r.status_code, 409)
        record.refresh_from_db()
        self.assertEqual(record.identitas["alamat"], "Versi Baru")
        r = self.client.post(url, {"aksi": "draft", "revisi": 1, "nama": "Nama Palsu"})
        self.assertTrue(r.context["form"].errors)
        record.refresh_from_db()
        self.assertNotEqual(record.nama, "Nama Palsu")

    def test_snapshots_and_historical_data_preserved_when_region_changes(self):
        record = self.draft()
        self.w.nama = "KANWIL DIUBAH"
        self.w.save()
        self.k.nama = "KANTOR DIUBAH"
        self.k.save()
        response = self.client.get(reverse("plkb:hasil", args=[record.pk]))
        self.assertContains(response, "KANWIL SINTETIS")
        self.assertContains(response, "KANTOR SINTETIS")

    def test_version_mismatch_is_never_silently_rescored(self):
        record = self.draft()
        KredensialPLKB.objects.filter(pk=record.pk).update(versi_katalog="old-version")
        for route in ("formulir", "hasil", "pdf"):
            self.assertEqual(self.client.get(reverse(f"plkb:{route}", args=[record.pk])).status_code, 404)


class OwnershipAndFlagTests(PlkbBase):
    def test_other_browser_cannot_get_or_post_any_endpoint(self):
        record = self.draft()
        stranger = Client()
        for route in ("detail", "formulir", "hasil", "pdf"):
            url = reverse(f"plkb:{route}", args=[record.pk])
            self.assertEqual(stranger.get(url).status_code, 404)
            self.assertEqual(stranger.post(url, {"aksi": "draft", "revisi": 0}).status_code, 404)
        record.refresh_from_db()
        self.assertEqual(record.revisi, 0)
        self.assertNotContains(stranger.get(reverse("kredensial:dashboard")), record.nama)
        own = self.client.get(reverse("kredensial:dashboard"))
        self.assertContains(own, record.nama)
        self.assertEqual(own.context["jumlah_kredensial"], 1)

    def test_flag_off_blocks_creation_edit_but_preserves_owned_results_pdf(self):
        record = self.draft()
        self.client.post(reverse("plkb:formulir", args=[record.pk]), self.complete(record))
        with override_settings(PLKB_AKTIF=False):
            self.assertNotContains(self.client.get(reverse("kredensial:dashboard")), ">Formulir PLKB</a>")
            for response in (self.client.get(self.url), self.create(),
                             self.client.get(reverse("plkb:api_kantor"), {"wilayah": self.w.pk}),
                             self.client.post(reverse("plkb:formulir", args=[record.pk]), {})):
                self.assertEqual(response.status_code, 404)
            for route in ("hasil", "pdf"):
                url = reverse(f"plkb:{route}", args=[record.pk])
                self.assertEqual(self.client.get(url).status_code, 200)
                self.assertEqual(Client().get(url).status_code, 404)
        self.assertEqual(KredensialPLKB.objects.count(), 1)

    def test_unowned_record_and_bad_cookie_stay_private(self):
        record = self.draft()
        KredensialPLKB.objects.filter(pk=record.pk).update(pemilik_browser=None)
        self.assertEqual(self.client.get(reverse("plkb:hasil", args=[record.pk])).status_code, 404)
        self.client.cookies["plkk_pemilik"] = "invalid"
        self.assertEqual(self.client.get(reverse("plkb:hasil", args=[record.pk])).status_code, 404)

    def test_sensitive_pages_are_not_cached(self):
        record = self.draft()
        for route in ("formulir", "hasil"):
            response = self.client.get(reverse(f"plkb:{route}", args=[record.pk]))
            self.assertIn("no-store", response["Cache-Control"])
            self.assertIn("Cookie", response["Vary"])


class DefaultFlagTests(TestCase):
    def test_default_off(self):
        self.assertFalse(settings.PLKB_AKTIF)
