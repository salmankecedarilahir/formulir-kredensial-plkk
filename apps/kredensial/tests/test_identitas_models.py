from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.kredensial.forms import IdentitasPemilikForm, IdentitasPLKKForm
from apps.kredensial.models import (
    IdentitasPemilik,
    IdentitasPLKK,
    JenisRumahSakit,
    Kredensial,
    StatusKepemilikan,
)

from .base import DataUjiMixin


class PilihanResmiTests(DataUjiMixin, TestCase):
    """Pilihan Jenis dan Status Kepemilikan harus persis sesuai formulir resmi."""

    def test_jenis_hanya_dua_pilihan_resmi(self):
        self.assertEqual(JenisRumahSakit.values, ["RUMAH_SAKIT_UMUM", "RUMAH_SAKIT_KHUSUS"])
        self.assertEqual(JenisRumahSakit.labels, ["Rumah sakit umum", "Rumah sakit khusus"])
        pilihan_model = [nilai for nilai, _ in IdentitasPLKK._meta.get_field("jenis").choices]
        pilihan_form = [nilai for nilai, _ in IdentitasPLKKForm().fields["jenis"].choices]
        self.assertEqual(pilihan_model, JenisRumahSakit.values)
        self.assertEqual(pilihan_form, JenisRumahSakit.values)  # tanpa opsi kosong/tambahan

    def test_status_kepemilikan_hanya_tiga_pilihan_resmi(self):
        self.assertEqual(StatusKepemilikan.values, ["PEMERINTAH_PUSAT", "PEMERINTAH_DAERAH", "SWASTA"])
        self.assertEqual(StatusKepemilikan.labels, ["Pemerintah pusat", "Pemerintah daerah", "Swasta"])
        pilihan_model = [nilai for nilai, _ in IdentitasPLKK._meta.get_field("status_kepemilikan").choices]
        pilihan_form = [nilai for nilai, _ in IdentitasPLKKForm().fields["status_kepemilikan"].choices]
        self.assertEqual(pilihan_model, StatusKepemilikan.values)
        self.assertEqual(pilihan_form, StatusKepemilikan.values)

    def test_form_menolak_pilihan_di_luar_formulir_resmi(self):
        plkk = self.buat_kredensial().identitas_plkk
        form = IdentitasPLKKForm(
            {"jenis": "RUMAH_SAKIT_JIWA", "status_kepemilikan": "BUMN"}, instance=plkk
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(set(form.errors), {"jenis", "status_kepemilikan"})

    def test_database_menolak_pilihan_di_luar_formulir_resmi(self):
        plkk = self.buat_kredensial().identitas_plkk
        for isian in ({"jenis": "LAINNYA"}, {"status_kepemilikan": "BUMN"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                IdentitasPLKK.objects.filter(pk=plkk.pk).update(**isian)

    def test_kosong_diizinkan_untuk_draft(self):
        plkk = self.buat_kredensial().identitas_plkk
        self.assertEqual((plkk.jenis, plkk.status_kepemilikan), ("", ""))


class IdentitasPLKKModelTests(DataUjiMixin, TestCase):
    def test_default_kosong_dan_isian_wajib(self):
        plkk = self.buat_kredensial().identitas_plkk
        for nama in (
            "alamat",
            "kode_pos",
            "nomor_telepon",
            "email",
            "npwp",
            "jenis",
            "status_kepemilikan",
            "nama_dokter_penanggung_jawab",
            "nomor_telepon_dokter_penanggung_jawab",
        ):
            self.assertEqual(getattr(plkk, nama), "", nama)
        self.assertEqual(plkk.field_kosong(), list(IdentitasPLKK.FIELD_WAJIB))
        self.assertNotIn("email", IdentitasPLKK.FIELD_WAJIB)  # e-mail opsional

    def test_nama_dan_kode_berasal_dari_snapshot_bukan_field_sendiri(self):
        plkk = self.buat_kredensial().identitas_plkk
        field_model = {f.name for f in IdentitasPLKK._meta.get_fields()}
        self.assertNotIn("nama", field_model)
        self.assertNotIn("kode_faskes", field_model)
        self.assertEqual((plkk.nama, plkk.kode_faskes), ("RS Alfa", "K001"))

    def test_nomor_dan_kode_disimpan_sebagai_teks_apa_adanya(self):
        plkk = self.buat_kredensial().identitas_plkk
        plkk.kode_pos = "01234"
        plkk.nomor_telepon = "0215550100"
        plkk.npwp = "01.234.567.8-901.000"
        plkk.nomor_telepon_dokter_penanggung_jawab = "+62 812-0000-0001"
        plkk.save()

        plkk = IdentitasPLKK.objects.get(pk=plkk.pk)
        self.assertEqual(plkk.kode_pos, "01234")  # angka 0 di depan tetap ada
        self.assertEqual(plkk.nomor_telepon, "0215550100")
        self.assertEqual(plkk.npwp, "01.234.567.8-901.000")
        self.assertEqual(plkk.nomor_telepon_dokter_penanggung_jawab, "+62 812-0000-0001")
        for nama in ("kode_pos", "nomor_telepon", "npwp"):
            self.assertIsInstance(getattr(plkk, nama), str)

    def test_field_kosong_menganggap_spasi_saja_sebagai_kosong(self):
        plkk = self.buat_kredensial().identitas_plkk
        plkk.alamat = "   \n "
        self.assertIn("alamat", plkk.field_kosong())
        plkk.alamat = "Jl. A"
        self.assertNotIn("alamat", plkk.field_kosong())


class IdentitasPemilikModelTests(DataUjiMixin, TestCase):
    def test_field_dan_isian_wajib(self):
        pemilik = self.buat_kredensial().identitas_pemilik
        self.assertEqual(
            (pemilik.nama_pemilik_pimpinan, pemilik.nomor_telepon, pemilik.email), ("", "", "")
        )
        self.assertEqual(pemilik.field_kosong(), ["nama_pemilik_pimpinan", "nomor_telepon"])
        # Istilah pada formulir resmi.
        self.assertEqual(
            [
                IdentitasPemilik._meta.get_field(nama).verbose_name
                for nama in ("nama_pemilik_pimpinan", "nomor_telepon", "email")
            ],
            ["Nama Pemilik/Pimpinan", "Nomor Telepon/Handphone", "Alamat e-mail"],
        )

    def test_nomor_telepon_disimpan_sebagai_teks(self):
        pemilik = self.buat_kredensial().identitas_pemilik
        pemilik.nomor_telepon = "081200000002"
        pemilik.save()
        self.assertEqual(IdentitasPemilik.objects.get(pk=pemilik.pk).nomor_telepon, "081200000002")


class RelasiOneToOneTests(DataUjiMixin, TestCase):
    def test_satu_kredensial_hanya_satu_identitas_plkk_dan_satu_pemilik(self):
        kredensial = Kredensial.objects.create(faskes=self.faskes, periode=2026)
        IdentitasPLKK.objects.create(kredensial=kredensial)
        IdentitasPemilik.objects.create(kredensial=kredensial)

        with self.assertRaises(IntegrityError), transaction.atomic():
            IdentitasPLKK.objects.create(kredensial=kredensial)
        with self.assertRaises(IntegrityError), transaction.atomic():
            IdentitasPemilik.objects.create(kredensial=kredensial)

    def test_akses_balik_dari_kredensial(self):
        kredensial = self.buat_kredensial()
        self.assertEqual(kredensial.identitas_plkk.kredensial, kredensial)
        self.assertEqual(kredensial.identitas_pemilik.kredensial, kredensial)
        self.assertEqual(Kredensial._meta.get_field("identitas_plkk").one_to_one, True)
        self.assertEqual(Kredensial._meta.get_field("identitas_pemilik").one_to_one, True)

    def test_identitas_ikut_terhapus_bersama_kredensial_tetapi_faskes_tidak(self):
        kredensial = self.buat_kredensial()
        kredensial.delete()
        self.assertFalse(IdentitasPLKK.objects.exists())
        self.assertFalse(IdentitasPemilik.objects.exists())
        self.faskes.refresh_from_db()  # master faskes tetap ada

    def test_identitas_lengkap_membutuhkan_kedua_bagian(self):
        kredensial = self.buat_kredensial()
        self.assertFalse(kredensial.identitas_lengkap)

        for nama, nilai in {
            "alamat": "Jl. A",
            "kode_pos": "12345",
            "nomor_telepon": "021555",
            "npwp": "123",
            "jenis": "RUMAH_SAKIT_UMUM",
            "status_kepemilikan": "SWASTA",
            "nama_dokter_penanggung_jawab": "dr. A",
            "nomor_telepon_dokter_penanggung_jawab": "0812",
        }.items():
            setattr(kredensial.identitas_plkk, nama, nilai)
        kredensial.identitas_plkk.save()
        self.assertFalse(kredensial.identitas_lengkap)  # pemilik belum terisi

        kredensial.identitas_pemilik.nama_pemilik_pimpinan = "Pimpinan A"
        kredensial.identitas_pemilik.nomor_telepon = "0813"
        kredensial.identitas_pemilik.save()
        self.assertTrue(kredensial.identitas_lengkap)


class SnapshotFaskesTests(DataUjiMixin, TestCase):
    def test_snapshot_diisi_dari_master_saat_dibuat(self):
        kredensial = self.buat_kredensial()
        self.assertEqual(
            (kredensial.nama_faskes_snapshot, kredensial.kode_faskes_snapshot, kredensial.wilayah_snapshot),
            ("RS Alfa", "K001", "DKI JAKARTA"),
        )
        self.assertFalse(kredensial.master_faskes_berubah)

    def test_snapshot_tidak_berubah_ketika_master_faskes_berubah(self):
        kredensial = self.buat_kredensial()

        self.faskes.nama_faskes = "RS Alfa Raya"
        self.faskes.kode_faskes = "K999"
        self.faskes.save()
        self.jakarta.nama = "DKI JAKARTA RAYA"
        self.jakarta.save()

        kredensial = Kredensial.objects.select_related("faskes__wilayah").get(pk=kredensial.pk)
        self.assertEqual(
            (kredensial.nama_faskes_snapshot, kredensial.kode_faskes_snapshot, kredensial.wilayah_snapshot),
            ("RS Alfa", "K001", "DKI JAKARTA"),
        )
        self.assertEqual(kredensial.faskes.nama_faskes, "RS Alfa Raya")  # referensi tetap ke master
        self.assertTrue(kredensial.master_faskes_berubah)
        self.assertEqual(str(kredensial), "RS Alfa - 2026")
        self.assertEqual(kredensial.identitas_plkk.nama, "RS Alfa")

    def test_snapshot_tidak_ditulis_ulang_saat_kredensial_disimpan_lagi(self):
        kredensial = self.buat_kredensial()
        self.faskes.nama_faskes = "RS Alfa Raya"
        self.faskes.save()

        kredensial.status = "IN_PROGRESS"
        kredensial.save()

        kredensial.refresh_from_db()
        self.assertEqual(kredensial.nama_faskes_snapshot, "RS Alfa")

    def test_snapshot_tidak_dapat_dipasangkan_manual_dengan_faskes_lain(self):
        lain = self.buat_faskes("K002", "RS Beta")
        kredensial = Kredensial(
            faskes=lain,
            periode=2026,
            nama_faskes_snapshot="RS PALSU",
            kode_faskes_snapshot="PALSU",
            wilayah_snapshot="WILAYAH PALSU",
        )
        kredensial.save()

        kredensial.refresh_from_db()
        self.assertEqual(
            (kredensial.nama_faskes_snapshot, kredensial.kode_faskes_snapshot, kredensial.wilayah_snapshot),
            ("RS Beta", "K002", "DKI JAKARTA"),
        )

    def test_snapshot_tidak_muncul_di_form_model(self):
        from django.forms import modelform_factory

        form = modelform_factory(Kredensial, fields="__all__")()
        for nama in ("nama_faskes_snapshot", "kode_faskes_snapshot", "wilayah_snapshot"):
            self.assertNotIn(nama, form.fields)


class FormIdentitasTests(DataUjiMixin, TestCase):
    def setUp(self):
        kredensial = self.buat_kredensial()
        self.plkk, self.pemilik = kredensial.identitas_plkk, kredensial.identitas_pemilik

    def test_draft_tidak_mewajibkan_isian_apa_pun(self):
        self.assertTrue(IdentitasPLKKForm({}, instance=self.plkk).is_valid())
        self.assertTrue(IdentitasPemilikForm({}, instance=self.pemilik).is_valid())

    def test_lanjut_mewajibkan_isian_wajib_tetapi_bukan_email(self):
        form_plkk = IdentitasPLKKForm({}, instance=self.plkk, lengkap=True)
        form_pemilik = IdentitasPemilikForm({}, instance=self.pemilik, lengkap=True)
        self.assertFalse(form_plkk.is_valid())
        self.assertFalse(form_pemilik.is_valid())
        self.assertEqual(set(form_plkk.errors), set(IdentitasPLKK.FIELD_WAJIB))
        self.assertEqual(set(form_pemilik.errors), set(IdentitasPemilik.FIELD_WAJIB))
        self.assertNotIn("email", form_plkk.errors)
        self.assertNotIn("email", form_pemilik.errors)

    def test_email_divalidasi_di_mode_draft_maupun_lanjut(self):
        for lengkap in (False, True):
            form = IdentitasPLKKForm({"email": "bukan-email"}, instance=self.plkk, lengkap=lengkap)
            self.assertFalse(form.is_valid())
            self.assertIn("email", form.errors)
            form = IdentitasPemilikForm({"email": "bukan@"}, instance=self.pemilik, lengkap=lengkap)
            self.assertFalse(form.is_valid())
            self.assertIn("email", form.errors)
        self.assertTrue(IdentitasPLKKForm({"email": "rs@example.test"}, instance=self.plkk).is_valid())

    def test_nomor_dan_kode_bila_diisi_harus_mengandung_angka(self):
        form = IdentitasPLKKForm(
            {"kode_pos": "abc", "nomor_telepon": "-", "npwp": "n/a", "nomor_telepon_dokter_penanggung_jawab": "xx"},
            instance=self.plkk,
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            set(form.errors), {"kode_pos", "nomor_telepon", "npwp", "nomor_telepon_dokter_penanggung_jawab"}
        )
        self.assertFalse(IdentitasPemilikForm({"nomor_telepon": "tidak ada"}, instance=self.pemilik).is_valid())

    def test_format_nomor_dan_npwp_longgar(self):
        form = IdentitasPLKKForm(
            {
                "kode_pos": "01234",
                "nomor_telepon": "+62 (21) 555-0100 ext. 2",
                "npwp": "01.234.567.8-901.000",  # format 15 digit berpemisah
                "nomor_telepon_dokter_penanggung_jawab": "0812 0000 0001",
            },
            instance=self.plkk,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(IdentitasPLKKForm({"npwp": "0123456789012345"}, instance=self.plkk).is_valid())  # 16 digit

    def test_tanpa_normalisasi_destruktif(self):
        form = IdentitasPLKKForm(
            {"alamat": "  Jl. A No. 1\n   Lt. 2  ", "kode_pos": " 01234 ", "nomor_telepon": "021  555-0100"},
            instance=self.plkk,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        plkk = IdentitasPLKK.objects.get(pk=self.plkk.pk)
        self.assertEqual(plkk.alamat, "Jl. A No. 1\n   Lt. 2")  # hanya spasi di ujung yang dibuang
        self.assertEqual(plkk.kode_pos, "01234")
        self.assertEqual(plkk.nomor_telepon, "021  555-0100")  # spasi/tanda baca di dalam tetap
