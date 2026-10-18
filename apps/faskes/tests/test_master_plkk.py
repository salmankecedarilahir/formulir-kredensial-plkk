"""Master PLKK: Wilayah -> Kantor Cabang -> Faskes. Import/rekonsiliasi (idempoten, tanpa hapus), model, dan API cascading.

Semua data fiktif (file Excel dibuat di folder temporary). Test dataset asli ada di test_dataset_asli.py.
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.faskes import importers
from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.faskes.tests.test_import_faskes import ImportFaskesTestBase
from apps.kredensial import services

HEADER = ["NO", "nama_wilayah", "nama_kantor", "KODE PLKK (kode faskes)", "NAMA PLKK (faskes)", "STATUS PKS"]

# 3 Kanwil, 5 kantor cabang, 7 faskes. "KOTA UJI" ada di dua wilayah (dua baris kantor berbeda).
MASTER = [
    HEADER,
    [1, "DKI JAKARTA", "JAKARTA PUSAT", "K001", "RS Alfa", "PKS"],
    [2, "DKI JAKARTA", "JAKARTA PUSAT", "K002", "RS Beta", "PKS"],
    [3, "DKI JAKARTA", "JAKARTA BARAT", "K003", "RS Gamma", "PKS"],
    [4, "JAWA BARAT", "KOTA UJI", "K004", "RS Delta", "PKS"],
    [5, "JAWA BARAT", "BANDUNG", "K005", "RS Alfa", "PKS"],  # nama sama dengan K001, kode berbeda
    [6, "JATIM", "KOTA UJI", "K006", "RS Epsilon", "PKS"],
    [7, "JATIM", "  SURABAYA  ", "K007", "RS  Zeta", "PKS"],  # spasi berlebih
]


class MasterBase(ImportFaskesTestBase):
    def impor(self, rows=MASTER, **opsi):
        path = self.buat_xlsx({"Sheet1": rows})
        return self.jalankan(path, master_plkk=True, **opsi)


class ImportMasterTests(MasterBase):
    def test_hirarki_wilayah_kantor_faskes(self):
        output = self.impor()
        self.assertEqual(Wilayah.objects.count(), 3)
        self.assertEqual(KantorCabang.objects.count(), 6)  # KOTA UJI dihitung per wilayah
        self.assertEqual(Faskes.objects.count(), 7)
        per_kantor = {(k.wilayah.nama, k.nama): sorted(k.faskes.values_list("kode_faskes", flat=True)) for k in KantorCabang.objects.select_related("wilayah")}
        self.assertEqual(per_kantor[("DKI JAKARTA", "JAKARTA PUSAT")], ["K001", "K002"])
        self.assertEqual(per_kantor[("DKI JAKARTA", "JAKARTA BARAT")], ["K003"])
        self.assertEqual(per_kantor[("JAWA BARAT", "KOTA UJI")], ["K004"])
        self.assertEqual(per_kantor[("JATIM", "KOTA UJI")], ["K006"])
        self.assertEqual(per_kantor[("JATIM", "SURABAYA")], ["K007"])  # spasi dirapikan
        self.assertEqual(Faskes.objects.get(kode_faskes="K007").nama_faskes, "RS Zeta")
        for f in Faskes.objects.select_related("kantor"):
            self.assertEqual(f.kantor.wilayah_id, f.wilayah_id)
        self.assertIn("Kanwil                     : 3", output)
        self.assertIn("Kantor Cabang              : 6", output)
        self.assertIn("Faskes                     : 7", output)
        self.assertIn("Created                    : 7", output)

    def test_hanya_empat_kolom_master_disimpan(self):
        self.impor()
        nama_field = {f.name for f in Faskes._meta.get_fields()}
        self.assertFalse({"status_pks", "no", "nomor"} & nama_field)
        self.assertNotIn("PKS", " ".join(str(v) for v in Faskes.objects.values_list("nama_faskes", flat=True)))

    def test_import_idempoten_tidak_menduplikasi(self):
        self.impor()
        pk_awal = dict(Faskes.objects.values_list("kode_faskes", "pk"))
        output = self.impor()
        self.assertEqual((Wilayah.objects.count(), KantorCabang.objects.count(), Faskes.objects.count()), (3, 6, 7))
        self.assertEqual(dict(Faskes.objects.values_list("kode_faskes", "pk")), pk_awal)
        self.assertIn("Created                    : 0", output)
        self.assertIn("Updated                    : 0", output)
        self.assertIn("Unchanged                  : 7", output)

    def test_nama_sama_kode_berbeda_tetap_dua_faskes_terpisah(self):
        self.impor()
        self.assertEqual(Faskes.objects.filter(nama_faskes="RS Alfa").count(), 2)

    def test_dry_run_tidak_mengubah_database(self):
        output = self.impor(dry_run=True)
        self.assertIn("DRY RUN", output)
        self.assertEqual((Wilayah.objects.count(), KantorCabang.objects.count(), Faskes.objects.count()), (0, 0, 0))

    def test_perubahan_kantor_diperbarui_pk_tetap(self):
        self.impor()
        pk = Faskes.objects.get(kode_faskes="K003").pk
        rows = [list(r) for r in MASTER]
        rows[3][2] = "JAKARTA SELATAN"  # K003 pindah kantor cabang (wilayah sama)
        output = self.impor(rows=rows)
        faskes = Faskes.objects.get(kode_faskes="K003")
        self.assertEqual((faskes.pk, faskes.kantor.nama), (pk, "JAKARTA SELATAN"))
        self.assertIn("kantor dipindah 1", output)
        self.assertEqual(Faskes.objects.count(), 7)

    def test_kode_sama_dengan_dua_lokasi_di_file_membatalkan_import(self):
        rows = [list(r) for r in MASTER] + [[8, "JATIM", "SURABAYA", "K001", "RS Alfa", "PKS"]]
        with self.assertRaisesMessage(CommandError, "K001"):
            self.impor(rows=rows)
        self.assertEqual(Faskes.objects.count(), 0)

    def test_kode_sama_nama_sama_kantor_beda_bukan_duplikat_identik(self):
        rows = [list(r) for r in MASTER] + [[8, "DKI JAKARTA", "JAKARTA BARAT", "K001", "RS Alfa", "PKS"]]
        with self.assertRaisesMessage(CommandError, "K001"):
            self.impor(rows=rows)
        self.assertEqual(Faskes.objects.count(), 0)

    def test_baris_kosong_dan_tidak_valid_dilewati(self):
        rows = [list(r) for r in MASTER] + [[None] * 6, [9, "JATIM", None, "K009", "RS Tanpa Kantor", "PKS"]]
        output = self.impor(rows=rows)
        self.assertEqual(Faskes.objects.count(), 7)
        self.assertIn("kantor kosong", output)

    def test_preset_tidak_dapat_digabung_dengan_kolom_manual(self):
        path = self.buat_xlsx({"Sheet1": MASTER})
        with self.assertRaises(CommandError):
            self.jalankan(path, master_plkk=True, kolom_kantor="nama_kantor")

    def test_header_tidak_cocok_dilaporkan_bukan_ditebak(self):
        rows = [["NO", "wilayah", "kantor", "kode", "nama"]] + [r[:5] for r in MASTER[1:]]
        with self.assertRaises(CommandError):
            self.impor(rows=rows)


class RekonsiliasiTests(MasterBase):
    def setUp(self):
        super().setUp()
        self.admin = get_user_model().objects.create_user("admin", password="x", is_staff=True)
        self.dki = Wilayah.objects.create(nama="DKI JAKARTA")
        # Master lama (tanpa kantor): K001 cocok, K900 dan K901 hanya ada di database lama (K901 dipakai kredensial).
        self.cocok = Faskes.objects.create(wilayah=self.dki, kode_faskes="K001", nama_faskes="RS Alfa")
        self.hanya_lama = Faskes.objects.create(wilayah=self.dki, kode_faskes="K900", nama_faskes="RS Lama")
        self.hanya_lama_dipakai = Faskes.objects.create(wilayah=self.dki, kode_faskes="K901", nama_faskes="RS Lama Dipakai")
        self.kredensial = services.buat_kredensial(faskes=self.hanya_lama_dipakai, periode=2026, dibuat_oleh=self.admin)
        self.kredensial_cocok = services.buat_kredensial(faskes=self.cocok, periode=2026, dibuat_oleh=self.admin)

    def test_faskes_cocok_dipertahankan_pk_dan_diberi_kantor(self):
        output = self.impor()
        self.cocok.refresh_from_db()
        self.assertEqual(self.cocok.kantor.nama, "JAKARTA PUSAT")
        self.assertEqual(Faskes.objects.filter(kode_faskes="K001").count(), 1)  # tidak ada duplikat master
        self.assertIn("Matched (kode sudah ada)   : 1", output)
        self.assertIn("kantor diisi 1", output)

    def test_existing_only_tidak_dihapus_dan_dipakai_kredensial_dilaporkan(self):
        output = self.impor()
        self.assertTrue(Faskes.objects.filter(pk=self.hanya_lama.pk).exists())
        self.assertTrue(Faskes.objects.filter(pk=self.hanya_lama_dipakai.pk).exists())
        self.hanya_lama_dipakai.refresh_from_db()
        self.assertIsNone(self.hanya_lama_dipakai.kantor)  # tidak ditebak
        self.assertIn("Existing only (hanya di DB): 2", output)
        self.assertIn("dipakai kredensial     : 1  <- PERLU KEPUTUSAN", output)
        self.assertIn("K901: RS Lama Dipakai  (kredensial: 1)", output)

    def test_kredensial_lama_tetap_valid_dan_snapshot_tidak_berubah(self):
        self.impor()
        self.kredensial.refresh_from_db()
        self.kredensial_cocok.refresh_from_db()
        self.assertEqual(self.kredensial.faskes_id, self.hanya_lama_dipakai.pk)
        self.assertEqual((self.kredensial.kode_faskes_snapshot, self.kredensial.nama_faskes_snapshot), ("K901", "RS Lama Dipakai"))
        self.assertEqual(self.kredensial_cocok.faskes_id, self.cocok.pk)
        self.assertEqual((self.kredensial_cocok.kode_faskes_snapshot, self.kredensial_cocok.nama_faskes_snapshot), ("K001", "RS Alfa"))
        self.client.force_login(self.admin)
        for k in (self.kredensial, self.kredensial_cocok):
            self.assertEqual(self.client.get(reverse("kredensial:detail", args=[k.pk])).status_code, 200)

    def test_faskes_lama_tanpa_kantor_tidak_muncul_di_api_cascading(self):
        self.impor()
        kantor_ids = list(KantorCabang.objects.filter(wilayah=self.dki).values_list("pk", flat=True))
        kode = set()
        for kid in kantor_ids:
            data = self.client.get(reverse("faskes:api_faskes"), {"wilayah": self.dki.pk, "kantor": kid}).json()
            kode |= {f["kode"] for f in data["results"]}
        self.assertEqual(kode, {"K001", "K002", "K003"})
        self.assertNotIn("K900", kode)
        self.assertNotIn("K901", kode)

    def test_nama_berbeda_tidak_ditimpa_tanpa_izin(self):
        Faskes.objects.filter(pk=self.cocok.pk).update(nama_faskes="RS Alfa Lama")
        with self.assertRaisesMessage(CommandError, "--perbarui-nama"):
            self.impor()
        self.assertIsNone(Faskes.objects.get(pk=self.cocok.pk).kantor)  # tidak ada perubahan parsial
        output = self.impor(perbarui_nama=True)
        self.assertEqual(Faskes.objects.get(pk=self.cocok.pk).nama_faskes, "RS Alfa")
        self.assertIn("nama 1", output)
        # snapshot kredensial tidak berubah walau nama master berubah
        self.kredensial_cocok.refresh_from_db()
        self.assertEqual(self.kredensial_cocok.nama_faskes_snapshot, "RS Alfa")

    def test_kode_sama_wilayah_beda_dilewati_dan_dilaporkan_bukan_dipindah(self):
        jabar = Wilayah.objects.create(nama="JAWA BARAT")
        Faskes.objects.create(wilayah=jabar, kode_faskes="K003", nama_faskes="RS Gamma")  # di file: DKI JAKARTA
        output = self.impor()
        f = Faskes.objects.get(kode_faskes="K003")
        self.assertEqual(f.wilayah_id, jabar.pk)  # tidak dipindah
        self.assertIsNone(f.kantor)
        self.assertIn("Conflicts                  : 1", output)
        self.assertIn("K003: file=DKI JAKARTA vs database=JAWA BARAT", output)

    def test_nama_sama_kode_beda_hanya_informasi_tidak_digabung(self):
        Faskes.objects.create(wilayah=self.dki, kode_faskes="LAMA-GAMMA", nama_faskes="RS Gamma")
        output = self.impor()
        self.assertIn("database LAMA-GAMMA vs file K003: RS Gamma", output)
        self.assertEqual(Faskes.objects.filter(nama_faskes="RS Gamma").count(), 2)

    def test_impor_ulang_setelah_rekonsiliasi_idempoten(self):
        self.impor()
        jumlah = Faskes.objects.count()
        output = self.impor()
        self.assertEqual(Faskes.objects.count(), jumlah)
        self.assertIn("Created                    : 0", output)
        self.assertIn("Updated                    : 0", output)


class ModelKantorTests(TestCase):
    def setUp(self):
        self.dki = Wilayah.objects.create(nama="DKI JAKARTA")
        self.jabar = Wilayah.objects.create(nama="JAWA BARAT")

    def test_nama_kantor_unik_per_wilayah_tanpa_beda_huruf(self):
        KantorCabang.objects.create(wilayah=self.dki, nama="BEKASI")
        with self.assertRaises(IntegrityError), transaction.atomic():
            KantorCabang.objects.create(wilayah=self.dki, nama="bekasi")
        KantorCabang.objects.create(wilayah=self.jabar, nama="BEKASI")  # wilayah lain: boleh
        self.assertEqual(KantorCabang.objects.filter(nama__iexact="bekasi").count(), 2)

    def test_faskes_dengan_kantor_wilayah_lain_ditolak_clean(self):
        kantor_jabar = KantorCabang.objects.create(wilayah=self.jabar, nama="BANDUNG")
        faskes = Faskes(wilayah=self.dki, kantor=kantor_jabar, kode_faskes="X1", nama_faskes="RS X")
        with self.assertRaises(ValidationError) as ctx:
            faskes.clean()
        self.assertIn("kantor", ctx.exception.message_dict)

    def test_kantor_boleh_kosong_untuk_faskes_lama(self):
        faskes = Faskes.objects.create(wilayah=self.dki, kode_faskes="X2", nama_faskes="RS Lama")
        faskes.full_clean()
        self.assertIsNone(faskes.kantor)

    def test_kantor_terproteksi_dari_penghapusan_bila_dipakai_faskes(self):
        from django.db.models import ProtectedError

        kantor = KantorCabang.objects.create(wilayah=self.dki, nama="DEPOK")
        Faskes.objects.create(wilayah=self.dki, kantor=kantor, kode_faskes="X3", nama_faskes="RS Depok")
        with self.assertRaises(ProtectedError):
            kantor.delete()


class ApiKantorFaskesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dki = Wilayah.objects.create(nama="DKI JAKARTA")
        cls.jabar = Wilayah.objects.create(nama="JAWA BARAT")
        cls.kosong = Wilayah.objects.create(nama="WILAYAH KOSONG")
        cls.pusat = KantorCabang.objects.create(wilayah=cls.dki, nama="JAKARTA PUSAT")
        cls.barat = KantorCabang.objects.create(wilayah=cls.dki, nama="JAKARTA BARAT")
        cls.bandung = KantorCabang.objects.create(wilayah=cls.jabar, nama="BANDUNG")
        Faskes.objects.create(wilayah=cls.dki, kantor=cls.pusat, kode_faskes="K002", nama_faskes="RS Beta")
        Faskes.objects.create(wilayah=cls.dki, kantor=cls.pusat, kode_faskes="K001", nama_faskes="RS Alfa")
        Faskes.objects.create(wilayah=cls.dki, kantor=cls.barat, kode_faskes="K003", nama_faskes="RS Gamma")
        Faskes.objects.create(wilayah=cls.dki, kode_faskes="K999", nama_faskes="RS Lama Tanpa Kantor")
        Faskes.objects.create(wilayah=cls.jabar, kantor=cls.bandung, kode_faskes="K004", nama_faskes="RS Delta")
        cls.url_kantor = reverse("faskes:api_kantor")
        cls.url_faskes = reverse("faskes:api_faskes")

    def test_kantor_hanya_milik_wilayah_terurut_nama(self):
        data = self.client.get(self.url_kantor, {"wilayah": self.dki.pk}).json()
        self.assertEqual([k["nama"] for k in data["results"]], ["JAKARTA BARAT", "JAKARTA PUSAT"])
        data = self.client.get(self.url_kantor, {"wilayah": self.jabar.pk}).json()
        self.assertEqual([k["nama"] for k in data["results"]], ["BANDUNG"])

    def test_kantor_respons_hanya_id_dan_nama(self):
        for item in self.client.get(self.url_kantor, {"wilayah": self.dki.pk}).json()["results"]:
            self.assertEqual(set(item), {"id", "nama"})

    def test_kantor_wilayah_tanpa_kantor_atau_tidak_ada_hasil_kosong(self):
        self.assertEqual(self.client.get(self.url_kantor, {"wilayah": self.kosong.pk}).json(), {"results": []})
        self.assertEqual(self.client.get(self.url_kantor, {"wilayah": 987654}).json(), {"results": []})

    def test_parameter_kantor_api_tidak_valid_400(self):
        for nilai in ["", "abc", "-1", "0", "1.5"]:
            with self.subTest(nilai=nilai):
                self.assertEqual(self.client.get(self.url_kantor, {"wilayah": nilai}).status_code, 400)
        self.assertEqual(self.client.get(self.url_kantor).status_code, 400)

    def test_faskes_menurut_wilayah_dan_kantor(self):
        data = self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": self.pusat.pk}).json()
        self.assertEqual([(f["kode"], f["nama"]) for f in data["results"]], [("K001", "RS Alfa"), ("K002", "RS Beta")])
        data = self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": self.barat.pk}).json()
        self.assertEqual([f["kode"] for f in data["results"]], ["K003"])

    def test_faskes_respons_hanya_field_yang_diperlukan(self):
        data = self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": self.pusat.pk}).json()
        for item in data["results"]:
            self.assertEqual(set(item), {"id", "nama", "kode", "label"})

    def test_kombinasi_wilayah_dan_kantor_tidak_cocok_kosong(self):
        data = self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": self.bandung.pk}).json()
        self.assertEqual(data, {"results": []})
        data = self.client.get(self.url_faskes, {"wilayah": self.jabar.pk, "kantor": self.pusat.pk}).json()
        self.assertEqual(data, {"results": []})

    def test_kantor_tidak_valid_400_dan_kantor_tanpa_faskes_kosong(self):
        for nilai in ["", "abc", "0", "-3"]:
            with self.subTest(nilai=nilai):
                self.assertEqual(self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": nilai}).status_code, 400)
        kosong = KantorCabang.objects.create(wilayah=self.dki, nama="KANTOR SEPI")
        self.assertEqual(self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": kosong.pk}).json(), {"results": []})

    def test_tanpa_parameter_kantor_semua_faskes_master_aktif_wilayah_tanpa_legacy(self):
        data = self.client.get(self.url_faskes, {"wilayah": self.dki.pk}).json()
        self.assertEqual({f["kode"] for f in data["results"]}, {"K001", "K002", "K003"})  # K999 legacy tidak ikut

    def test_faskes_legacy_tidak_pernah_muncul_dan_tidak_memengaruhi_label(self):
        # Legacy bernama sama dengan faskes aktif (kode berbeda): tidak digabung, tidak tampil, label tidak berubah.
        Faskes.objects.create(wilayah=self.dki, kode_faskes="LAMA-ALFA", nama_faskes="RS Alfa")
        for params in ({"wilayah": self.dki.pk}, {"wilayah": self.dki.pk, "kantor": self.pusat.pk}):
            data = self.client.get(self.url_faskes, params).json()
            kode = {f["kode"] for f in data["results"]}
            self.assertNotIn("LAMA-ALFA", kode)
            self.assertNotIn("K999", kode)
            alfa = next(f for f in data["results"] if f["kode"] == "K001")
            self.assertEqual(alfa["label"], "RS Alfa")  # tanpa kode: nama tidak dianggap kembar oleh faskes legacy
        self.assertEqual(Faskes.objects.filter(nama_faskes="RS Alfa").count(), 2)  # kedua record tetap terpisah

    def test_faskes_bukan_rumah_sakit_tidak_ikut(self):
        from apps.faskes.models import ScopeRumahSakit

        Faskes.objects.filter(kode_faskes="K001").update(scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)
        data = self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": self.pusat.pk}).json()
        self.assertEqual([f["kode"] for f in data["results"]], ["K002"])

    def test_hanya_get_dan_tanpa_data_sensitif(self):
        self.assertEqual(self.client.post(self.url_kantor, {"wilayah": self.dki.pk}).status_code, 405)
        self.assertEqual(self.client.post(self.url_faskes, {"wilayah": self.dki.pk}).status_code, 405)
        isi = self.client.get(self.url_faskes, {"wilayah": self.dki.pk, "kantor": self.pusat.pk}).content.decode().lower()
        for terlarang in ("status_pks", "scope", "created_at", "updated_at", "wilayah_id", "kantor_id"):
            self.assertNotIn(terlarang, isi)


class UrutanImporterTests(TestCase):
    def test_preset_memakai_header_master_yang_dikonfirmasi(self):
        self.assertEqual(
            importers.PRESET_MASTER_PLKK,
            {
                "kolom_kode": "KODE PLKK (kode faskes)",
                "kolom_nama": "NAMA PLKK (faskes)",
                "kolom_wilayah": "nama_wilayah",
                "kolom_kantor": "nama_kantor",
            },
        )
