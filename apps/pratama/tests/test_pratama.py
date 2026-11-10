import hashlib
import re
from pathlib import Path
from unittest import mock
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from apps.faskes import klasifikasi
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, Wilayah
from apps.kredensial.models import Kredensial, IdentitasPLKK, AspekLegalitas
from apps.kredensial.services import buat_kredensial, FaskesTidakEligible
from apps.pratama import dokumen, katalog, services
from apps.pratama.forms import FormulirPratamaForm
from apps.pratama.models import FormulirPratama
from apps.pratama.scoring import hitung


def jawaban_max():
    return {**{i["kode"]: "YA" for i in katalog.LEGALITAS}, **{
        i["kode"]: max(i["pilihan"], key=lambda p: p["skor"])["kode"] for i in katalog.ITEM_SKOR}}


def dokumen_lengkap(test):
    """Anggap dokumen legalitas Pratama lengkap: test alur/PDF lama menjawab Ya tanpa upload (aturan dokumen diuji di
    test_dokumen.py)."""
    from apps.kredensial.legalitas import EvaluasiDokumen

    semua = (*dokumen.JENIS_DOKUMEN_BUTIR, *dokumen.JENIS_BUKTI_BUTIR)
    patcher = mock.patch.object(dokumen, "evaluasi", side_effect=lambda *a, **k: {
        kode: EvaluasiDokumen(True, "Dokumen uji.") for kode in semua})
    patcher.start()
    test.addCleanup(patcher.stop)


def jawaban_total(total):
    # Independent exhaustive reachability, rather than hardcoded expected implementation outputs.
    reachable = {0: {}}
    for aspek in katalog.ASPEK:
        for item in aspek["items"]:
            reachable = {score + p["skor"] * aspek["bobot"]: {**answers, item["kode"]: p["kode"]}
                         for score, answers in reachable.items() for p in item["pilihan"]}
    return reachable[total]


class KatalogTests(SimpleTestCase):
    def test_maksimum_dan_jumlah_butir(self):
        self.assertEqual([(len(a["items"]), a["maksimum"], a["bobot"]) for a in katalog.ASPEK],
                         [(7, 8, 4), (25, 28, 3), (6, 12, 2)])
        self.assertEqual(len(katalog.LEGALITAS), 5)
        self.assertEqual(len(katalog.IDENTITAS), 11)
        self.assertEqual(len(katalog.JENIS), 4)
        self.assertEqual(katalog.MAKSIMUM, 140)

    def test_sel_kosong_tidak_dikarang(self):
        p = next(i for i in katalog.ITEM_SKOR if i["kode"] == "sarpras_91")["pilihan"][0]
        self.assertIsNone(p["label"])
        self.assertEqual(p["skor"], 0)
        self.assertIn("label C91 kosong", katalog.label_pilihan(p))

    def test_katalog_runtime_ikut_paket_deployment_tanpa_workbook_raw(self):
        import json
        cfg = json.loads((settings.BASE_DIR / "vercel.json").read_text())
        include = cfg["functions"]["config/wsgi.py"]["includeFiles"]
        self.assertIn("apps/pratama/workbook.json", include)
        self.assertNotIn("data/raw", include)

    def test_seluruh_katalog_sesuai_workbook_asli(self):
        source = settings.BASE_DIR / "data/raw" / katalog.SUMBER["sumber"]
        if not source.is_file():
            self.skipTest("Workbook sumber tidak dibundel di Git; audit silang memerlukan template lokal.")
        import openpyxl
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), katalog.SUMBER["workbook_sha256"])
        w = openpyxl.load_workbook(source, data_only=False)
        try:
            self.assertEqual(w.sheetnames, [katalog.SUMBER["sheet"]])
            s = w[katalog.SUMBER["sheet"]]
            self.assertEqual([dict(sel=c.coordinate, nilai=c.value, tipe=c.data_type)
                              for row in s for c in row if c.value is not None], katalog.SUMBER["inventaris"])
            self.assertEqual(len(s.data_validations.dataValidation), 0)
            self.assertEqual(katalog.SUMBER["formulas"], [])
            for item in katalog.ITEM_SKOR:
                start = int(item["kode"].rsplit("_", 1)[1])
                self.assertEqual(item["label"], s[f"B{start}"].value.strip())
                for p in item["pilihan"]:
                    row = int(p["kode"][1:])
                    raw = s[f"C{row}"].value
                    self.assertEqual(p["label"], str(raw).lstrip(":").strip() if raw is not None else None)
                    self.assertEqual(p["skor"], s[f"D{row}"].value)
        finally:
            w.close()


class ScoringTests(SimpleTestCase):
    def test_maksimum_140(self):
        hasil = hitung(jawaban_max())
        self.assertEqual((hasil["total"], hasil["persentase"], hasil["kategori"]), (140, 100, "A"))

    def test_minimum_bukan_nol_hari_dan_jam_minimal_satu(self):
        values = {i["kode"]: min(i["pilihan"], key=lambda p: p["skor"])["kode"] for i in katalog.ITEM_SKOR}
        self.assertEqual(hitung(values)["total"], 4)

    def test_batas_kategori_sebelum_pembulatan(self):
        for total, kategori in [(69, "C"), (70, "B"), (71, "B"), (104, "B"), (105, "B"), (106, "A")]:
            with self.subTest(total=total):
                hasil = hitung(jawaban_total(total))
                self.assertEqual(hasil["total"], total)
                self.assertEqual(hasil["kategori"], kategori)

    def test_kosong_tidak_dihitung_nol(self):
        hasil = hitung({})
        self.assertFalse(hasil["lengkap"])
        self.assertIsNone(hasil["total"])
        self.assertIsNone(hasil["kategori"])

    def test_tolak_kode_atau_angka_palsu(self):
        for values in [{"sdm_37": "999"}, {"skor_total": "140"}, {"sdm_37": 1}, {"sdm_37": True}, []]:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                hitung(values)

    def test_legalitas_tidak_mengubah_skor(self):
        answers = jawaban_max()
        for i in katalog.LEGALITAS:
            answers[i["kode"]] = "TIDAK"
        self.assertEqual(hitung(answers)["total"], 140)


@override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, AUTH_WAJIB=False)
class AlurTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = Wilayah.objects.create(nama="WILAYAH SINTETIS")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.w, nama="KANTOR SINTETIS")
        cls.fs = {jenis: Faskes.objects.create(wilayah=cls.w, kantor=cls.kantor,
                  kode_faskes=f"SINTETIS-{i}", nama_faskes=f"SINTETIS {jenis}", jenis_faskes=jenis)
                  for i, jenis in enumerate(JenisFaskes.values)}

    def setUp(self):
        dokumen_lengkap(self)

    def buat(self, jenis="KLINIK", year=2026):
        return buat_kredensial(faskes=self.fs[jenis], periode=year)

    def payload(self, **kwargs):
        data = {i["kode"]: "Sintetis" for i in katalog.IDENTITAS}
        data.update(email="klinik@example.test", email_pemilik="pemilik@example.test",
                    kode_pos="00123", nomor_telepon="081200000001", telepon_dokter="081200000002",
                    telepon_pemilik="081200000003", npwp="01.234.567.8-901.000",
                    status_kepemilikan="Swasta", revisi="0", aksi="selesai", **jawaban_max())
        data.update(kwargs)
        return data

    def test_pilih_kelima_jenis_routing_backend(self):
        for jenis in ["RUMAH_SAKIT", *katalog.JENIS]:
            with self.subTest(jenis=jenis):
                f = self.fs[jenis]
                response = self.client.post(reverse("kredensial:baru"),
                    dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=f.pk, periode=2027,
                         jenis_formulir="RS", jenis="RUMAH_SAKIT"))
                k = Kredensial.objects.get(faskes=f)
                target = "kredensial:identitas" if jenis == "RUMAH_SAKIT" else "pratama:formulir"
                self.assertRedirects(response, reverse(target, args=[k.pk]))
                self.assertEqual(k.jenis_formulir, "RS" if jenis == "RUMAH_SAKIT" else "PRATAMA")
                if jenis != "RUMAH_SAKIT":
                    self.assertFalse(IdentitasPLKK.objects.filter(kredensial=k).exists())
                    self.assertFalse(AspekLegalitas.objects.filter(kredensial=k).exists())
                    self.assertEqual(k.pratama.jawaban, {})

    def test_belum_diverifikasi_dan_lainnya_tidak_ditebak(self):
        for jenis in ["BELUM_DIVERIFIKASI", "LAINNYA"]:
            with self.subTest(jenis=jenis), self.assertRaises(FaskesTidakEligible):
                self.buat(jenis)
        self.assertEqual(Kredensial.objects.count(), 0)

    def test_direct_post_belum_diverifikasi_ditolak(self):
        f = self.fs["BELUM_DIVERIFIKASI"]
        response = self.client.post(reverse("kredensial:baru"),
            dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=f.pk, periode=2027))
        self.assertContains(response, "belum diverifikasi")
        self.assertFalse(Kredensial.objects.exists())

    def test_seluruh_empat_jenis_mengikuti_klasifikasi_pada_pertanyaan_7(self):
        for jenis, label in katalog.JENIS.items():
            with self.subTest(jenis=jenis):
                k = self.buat(jenis)
                form = FormulirPratamaForm(kredensial=k)
                self.assertEqual(form["jenis"].value(), jenis)
                self.assertTrue(form.fields["jenis"].disabled)
                self.assertContains(self.client.get(reverse("pratama:formulir", args=[k.pk])), label)

    def test_simpan_buka_kembali_dan_hasil_lengkap(self):
        k = self.buat()
        r = self.client.post(reverse("pratama:formulir", args=[k.pk]), self.payload(total="999999"))
        self.assertRedirects(r, reverse("pratama:hasil", args=[k.pk]))
        record = FormulirPratama.objects.get(kredensial=k)
        self.assertTrue(record.selesai)
        self.assertEqual(record.revisi, 1)
        self.assertNotIn("total", record.jawaban)
        self.assertEqual(record.identitas["kode_pos"], "00123")
        r = self.client.get(reverse("pratama:hasil", args=[k.pk]))
        self.assertContains(r, "Total 140 / 140")
        self.assertContains(r, "Kategori A")
        self.assertEqual(r.context["hasil"]["total"], 140)
        r = self.client.get(reverse("pratama:formulir", args=[k.pk]))
        self.assertEqual(r.context["form"]["email"].value(), "klinik@example.test")
        self.assertRedirects(self.client.get(reverse("kredensial:detail", args=[k.pk])), reverse("pratama:hasil", args=[k.pk]))

    def test_hasil_menampilkan_tanggal_penilaian_panjang(self):
        k = self.buat()
        self.client.post(reverse("pratama:formulir", args=[k.pk]), self.payload(tanggal_penilaian="2026-11-10"))
        self.assertEqual(FormulirPratama.objects.get(kredensial=k).identitas["tanggal_penilaian"], "2026-11-10")
        r = self.client.get(reverse("pratama:hasil", args=[k.pk]))
        self.assertContains(r, "<dd>10 November 2026</dd>", html=True)
        self.assertNotContains(r, "2026-11-10")

    def test_formulir_tanpa_dropdown_skor_seperti_formulir_rs(self):
        k = self.buat()
        html = self.client.get(reverse("pratama:formulir", args=[k.pk])).content.decode()
        for item in (*katalog.LEGALITAS, *katalog.ITEM_SKOR):
            with self.subTest(item=item["kode"]):
                self.assertNotIn(f'<select name="{item["kode"]}"', html)
                for p in item["pilihan"]:
                    self.assertIn(f'type="radio" name="{item["kode"]}" value="{p["kode"]}"', html)
        self.assertNotRegex(html.lower(), r"skor|bobot|maks\.")
        self.assertIn("Dokter spesialis", html)
        self.assertIn("(tanpa label pada formulir sumber)", html)
        # dropdown hanya untuk identitas (jenis terkunci, status kepemilikan), bukan butir penilaian; dropdown "Jenis
        # dokter" tabel Rekap SIP Dokter (prefix baris rekap) bukan bagian formulir penilaian
        pilihan = [n for n in re.findall(r'<select name="([^"]+)"', html) if not re.match(r"(baru\d+|r\d+)-", n)]
        self.assertEqual(sorted(pilihan), ["jenis", "status_kepemilikan"])

    def test_jawaban_radio_tersimpan_dihitung_server_dan_terpilih_saat_dibuka_kembali(self):
        k = self.buat()
        jawaban = {i["kode"]: min(i["pilihan"], key=lambda p: p["skor"])["kode"] for i in katalog.ITEM_SKOR}
        dokter_spesialis = next(i for i in katalog.ITEM_SKOR if i["kode"] == "sdm_39")
        jawaban["sdm_39"] = max(dokter_spesialis["pilihan"], key=lambda p: p["skor"])["kode"]  # campuran nilai min/maks
        self.client.post(reverse("pratama:formulir", args=[k.pk]), self.payload(**jawaban))
        harapan = hitung({**{i["kode"]: "YA" for i in katalog.LEGALITAS}, **jawaban})
        self.assertEqual(self.client.get(reverse("pratama:hasil", args=[k.pk])).context["hasil"]["total"], harapan["total"])
        self.assertEqual(harapan["maksimum"], 140)
        html = self.client.get(reverse("pratama:formulir", args=[k.pk])).content.decode()
        for kode, nilai in jawaban.items():
            with self.subTest(kode=kode):
                self.assertRegex(html, rf'type="radio" name="{kode}" value="{nilai}"[^>]*checked')

    def test_draft_parsial_dan_validasi_kelengkapan(self):
        k = self.buat()
        url = reverse("pratama:formulir", args=[k.pk])
        r = self.client.post(url, dict(revisi="0", aksi="selesai"))
        self.assertTrue(r.context["form"].errors)
        self.assertEqual(FormulirPratama.objects.get(kredensial=k).revisi, 0)
        self.assertRedirects(self.client.post(url, dict(revisi="0", aksi="draft", alamat="Alamat sintetis")), reverse("pratama:hasil", args=[k.pk]))
        r = self.client.get(reverse("pratama:hasil", args=[k.pk]))
        self.assertIsNone(r.context["hasil"]["total"])
        self.assertFalse(r.context["record"].selesai)

    def test_validasi_email_pilihan_dan_tanggal(self):
        k = self.buat()
        for field, value in [("email", "bukan email"), ("sdm_37", "999"), ("tanggal_penilaian", "2026-02-31"), ("status_kepemilikan", "Buatan")]:
            with self.subTest(field=field):
                f = FormulirPratamaForm(self.payload(**{field: value}), kredensial=k, lengkap=True)
                self.assertFalse(f.is_valid())
                self.assertIn(field, f.errors)

    def test_tamper_jenis_atau_nama_ditolak(self):
        k = self.buat()
        for field, value in [("jenis", "PUSKESMAS"), ("nama", "Faskes lain")]:
            with self.subTest(field=field):
                f = FormulirPratamaForm(self.payload(**{field: value}), kredensial=k, lengkap=True)
                self.assertFalse(f.is_valid())
                self.assertIn(field, f.errors)

    def test_tidak_bisa_memakai_seluruh_endpoint_rs(self):
        k = self.buat()
        # Aksi dokumen legalitas (legalitas/dokumen/...) dipakai bersama Formulir Pratama: lihat test_dokumen.py.
        for suffix in ["identitas/", "legalitas/", "review/", "sdm/", "sdm/kandidat/tambah/", "sarana-prasarana/",
                       "aspek-lainnya/", "dokumen-akhir/generate/", "sdm/rekap-sip/simpan/", "sdm/rekap-sip/upload/"]:
            for method in [self.client.get, self.client.post]:
                with self.subTest(suffix=suffix, method=method.__name__):
                    unsupported = (suffix == "review/" and method.__name__ == "post"
                                   or suffix == "dokumen-akhir/generate/" and method.__name__ == "get")
                    self.assertEqual(method(f"/kredensial/{k.pk}/{suffix}").status_code, 405 if unsupported else 404)
        self.assertFalse(IdentitasPLKK.objects.filter(kredensial=k).exists())

    def test_rs_tidak_bisa_memakai_url_pratama(self):
        k = self.buat("RUMAH_SAKIT")
        for name in ["pratama:formulir", "pratama:hasil"]:
            self.assertEqual(self.client.get(reverse(name, args=[k.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("pratama:formulir", args=[k.pk]), self.payload()).status_code, 404)
        self.assertTrue(IdentitasPLKK.objects.filter(kredensial=k).exists())

    def test_rs_tetap_bisa_membuka_semua_aspek(self):
        k = self.buat("RUMAH_SAKIT")
        for suffix in ["", "identitas/", "legalitas/", "sdm/", "sarana-prasarana/", "aspek-lainnya/", "review/"]:
            with self.subTest(suffix=suffix):
                self.assertEqual(self.client.get(f"/kredensial/{k.pk}/{suffix}").status_code, 200)

    def test_flag_off_mempertahankan_hasil_dan_menolak_pengisian(self):
        k = self.buat()
        for flag in ["KLASIFIKASI_FASKES_AKTIF", "FORMULIR_PRATAMA_AKTIF"]:
            with self.subTest(flag=flag), override_settings(**{flag: False}):
                self.assertEqual(self.client.get(reverse("pratama:formulir", args=[k.pk])).status_code, 404)
                self.assertEqual(self.client.post(reverse("pratama:formulir", args=[k.pk]), self.payload()).status_code, 404)
                self.assertEqual(self.client.get(reverse("pratama:hasil", args=[k.pk])).status_code, 200)
                with self.assertRaises(FaskesTidakEligible):
                    self.buat("KLINIK", year=2027)

    def test_flag_klasifikasi_off_tetap_semantik_legacy_tanpa_menebak_jenis(self):
        with override_settings(KLASIFIKASI_FASKES_AKTIF=False):
            k = self.buat("BELUM_DIVERIFIKASI")
            self.assertEqual(k.jenis_formulir, "RS")
            self.assertEqual(k.jenis_faskes_snapshot, "BELUM_DIVERIFIKASI")

    def test_otorisasi_klasifikasi_tidak_dilonggarkan(self):
        f = self.fs["BELUM_DIVERIFIKASI"]
        url = reverse("faskes:klasifikasi", args=[f.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, dict(jenis="KLINIK")).status_code, 404)
        f.refresh_from_db()
        self.assertEqual(f.jenis_faskes, "BELUM_DIVERIFIKASI")

    def test_perubahan_klasifikasi_mengunci_edit_tetapi_histori_tetap(self):
        k = self.buat()
        Faskes.objects.filter(pk=k.faskes_id).update(jenis_faskes="PUSKESMAS")
        self.assertEqual(self.client.get(reverse("pratama:formulir", args=[k.pk])).status_code, 404)
        self.assertContains(self.client.get(reverse("pratama:hasil", args=[k.pk])), "Klasifikasi master telah berubah")
        with self.assertRaises(PermissionDenied):
            services.simpan(pk=k.pk, data=self.payload(), lengkap=True, user=None)
        k.refresh_from_db()
        self.assertEqual(k.jenis_faskes_snapshot, "KLINIK")

    def test_tidak_ada_lost_update_dari_tab_lama(self):
        k = self.buat()
        _, ok = services.simpan(pk=k.pk, data=self.payload(), lengkap=True, user=None)
        self.assertTrue(ok)
        form, ok = services.simpan(pk=k.pk, data=self.payload(alamat="Menimpa"), lengkap=True, user=None)
        self.assertFalse(ok)
        self.assertIn("tab lain", str(form.non_field_errors()))
        self.assertNotEqual(FormulirPratama.objects.get(kredensial=k).identitas["alamat"], "Menimpa")

    def test_service_menolak_katalog_berubah_dan_mode_terkunci(self):
        k = self.buat()
        FormulirPratama.objects.filter(kredensial=k).update(versi_katalog="versi_lain")
        with self.assertRaises(ValidationError):
            services.simpan(pk=k.pk, data=self.payload(), lengkap=True, user=None)
        self.assertEqual(self.client.get(reverse("pratama:hasil", args=[k.pk])).status_code, 404)
        FormulirPratama.objects.filter(kredensial=k).update(versi_katalog=katalog.VERSI)
        Kredensial.objects.filter(pk=k.pk).update(status="READY_FOR_EXPORT")
        with self.assertRaises(PermissionDenied):
            services.simpan(pk=k.pk, data=self.payload(), lengkap=True, user=None)

    def test_stale_master_dan_pembuatan_duplikat_tidak_bisa_bypass_service(self):
        stale = self.fs["KLINIK"]
        Faskes.objects.filter(pk=stale.pk).update(jenis_faskes="BELUM_DIVERIFIKASI")
        with self.assertRaises(FaskesTidakEligible):
            buat_kredensial(faskes=stale, periode=2026)
        self.assertFalse(Kredensial.objects.exists())

    def test_kombinasi_snapshot_tidak_valid_ditolak_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Kredensial.objects.create(faskes=self.fs["KLINIK"], periode=2026,
                                       jenis_formulir="PRATAMA", jenis_faskes_snapshot="RUMAH_SAKIT")

    def test_penghapusan_rs_tidak_menghapus_pratama(self):
        from apps.kredensial.services import hapus_kredensial, KredensialTidakBisaDihapus
        k = self.buat()
        with self.assertRaisesMessage(KredensialTidakBisaDihapus, "Pratama belum tersedia"):
            hapus_kredensial(k.pk)
        self.assertTrue(Kredensial.objects.filter(pk=k.pk).exists())
        self.assertTrue(FormulirPratama.objects.filter(kredensial=k).exists())
