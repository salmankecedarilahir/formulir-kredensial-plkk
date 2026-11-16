from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.faskes.models import Faskes, ScopeRumahSakit, Wilayah
from apps.kredensial import services
from apps.kredensial.models import IdentitasPemilik, IdentitasPLKK, Kredensial, StatusKredensial

from .base import DataUjiMixin


class KredensialModelTests(DataUjiMixin, TestCase):
    def test_status_awal_draft(self):
        kredensial = Kredensial.objects.create(faskes=self.faskes, periode=2026)
        self.assertEqual(kredensial.status, StatusKredensial.DRAFT)
        self.assertIsNotNone(kredensial.created_at)
        self.assertIsNotNone(kredensial.updated_at)

    def test_satu_faskes_boleh_memiliki_banyak_kredensial(self):
        # Histori per periode; pada periode yang sama dibedakan oleh versi.
        Kredensial.objects.create(faskes=self.faskes, periode=2025)
        Kredensial.objects.create(faskes=self.faskes, periode=2026)
        Kredensial.objects.create(faskes=self.faskes, periode=2026, versi=2)
        self.assertEqual(self.faskes.kredensial.count(), 3)

    def test_faskes_dengan_histori_kredensial_tidak_dapat_dihapus(self):
        Kredensial.objects.create(faskes=self.faskes, periode=2026)
        with self.assertRaises(ProtectedError):
            self.faskes.delete()

    def test_status_tersedia(self):
        self.assertEqual(
            StatusKredensial.values,
            ["DRAFT", "IN_PROGRESS", "READY_FOR_EXPORT", "WAITING_SIGNED_DOCUMENT", "COMPLETED"],
        )


class VersiKredensialTests(DataUjiMixin, TestCase):
    def test_versi_default_1(self):
        self.assertEqual(Kredensial.objects.create(faskes=self.faskes, periode=2026).versi, 1)

    def test_faskes_periode_versi_unik(self):
        Kredensial.objects.create(faskes=self.faskes, periode=2026)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Kredensial.objects.create(faskes=self.faskes, periode=2026, versi=1)

    def test_versi_berbeda_atau_periode_berbeda_atau_faskes_berbeda_diizinkan(self):
        lain = self.buat_faskes("K002", "RS Beta")
        Kredensial.objects.create(faskes=self.faskes, periode=2026, versi=1)
        Kredensial.objects.create(faskes=self.faskes, periode=2026, versi=2)
        Kredensial.objects.create(faskes=self.faskes, periode=2027, versi=1)
        Kredensial.objects.create(faskes=lain, periode=2026, versi=1)
        self.assertEqual(Kredensial.objects.count(), 4)

    def test_versi_harus_positif(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Kredensial.objects.create(faskes=self.faskes, periode=2026, versi=0)
        kredensial = Kredensial(faskes=self.faskes, periode=2026, versi=0)
        with self.assertRaises(ValidationError) as ctx:
            kredensial.full_clean(exclude=["nama_faskes_snapshot", "kode_faskes_snapshot", "wilayah_snapshot"])
        self.assertIn("versi", ctx.exception.message_dict)


class ServiceBuatKredensialTests(DataUjiMixin, TestCase):
    def test_membuat_draft_versi_1_dengan_identitas_kosong(self):
        kredensial = services.buat_kredensial(faskes=self.faskes, periode=2026, dibuat_oleh=self.admin)

        self.assertEqual((kredensial.status, kredensial.versi, kredensial.dibuat_oleh), ("DRAFT", 1, self.admin))
        self.assertEqual(kredensial.identitas_plkk.field_kosong(), list(IdentitasPLKK.FIELD_WAJIB))
        self.assertEqual(kredensial.identitas_pemilik.field_kosong(), list(IdentitasPemilik.FIELD_WAJIB))
        self.assertFalse(kredensial.identitas_lengkap)

    def test_faskes_dan_periode_yang_sama_menjadi_pengajuan_baru_bernomor_berikutnya(self):
        pertama = self.buat_kredensial()
        kedua = self.buat_kredensial()
        ketiga = self.buat_kredensial()

        self.assertEqual([k.versi for k in (pertama, kedua, ketiga)], [1, 2, 3])
        self.assertEqual(len({pertama.pk, kedua.pk, ketiga.pk}), 3)
        pertama.refresh_from_db()
        self.assertEqual((pertama.versi, pertama.status), (1, StatusKredensial.DRAFT))

    def test_periode_lain_diizinkan(self):
        self.buat_kredensial(periode=2026)
        self.buat_kredensial(periode=2027)
        self.assertEqual(self.faskes.kredensial.count(), 2)

    def test_balapan_nomor_pengajuan_dihitung_ulang(self):
        ada = Kredensial.objects.create(faskes=self.faskes, periode=2026)
        # Perhitungan pertama belum melihatnya (dibuat bersamaan lewat jalur lain); constraint DB menolak nomor 1,
        # nomor dihitung ulang dalam savepoint dan pengajuan baru tetap dibuat.
        asli = services.nomor_pengajuan_berikutnya
        with mock.patch.object(services, "nomor_pengajuan_berikutnya", side_effect=[1, asli(self.faskes, 2026)]):
            baru = services.buat_kredensial(faskes=self.faskes, periode=2026)
        self.assertEqual((ada.versi, baru.versi), (1, 2))
        self.assertTrue(baru.identitas_plkk)

    def test_bentrok_nomor_berulang_berhenti_tanpa_data_setengah_jadi(self):
        Kredensial.objects.create(faskes=self.faskes, periode=2026)
        with mock.patch.object(services, "nomor_pengajuan_berikutnya", return_value=1):
            with self.assertRaises(services.NomorPengajuanBentrok):
                services.buat_kredensial(faskes=self.faskes, periode=2026)
        self.assertEqual(Kredensial.objects.count(), 1)
        self.assertEqual(IdentitasPLKK.objects.count(), 0)

    def test_pelanggaran_constraint_lain_tidak_dicoba_ulang(self):
        with mock.patch.object(services, "nomor_pengajuan_berikutnya", return_value=0):  # melanggar versi >= 1
            with self.assertRaises(IntegrityError):
                services.buat_kredensial(faskes=self.faskes, periode=2026)
        self.assertFalse(Kredensial.objects.exists())

    def test_faskes_bukan_rumah_sakit_ditolak(self):
        bukan = self.buat_faskes("K900", "KLINIK X", scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)
        with self.assertRaises(services.FaskesTidakEligible):
            services.buat_kredensial(faskes=bukan, periode=2026)
        self.assertFalse(Kredensial.objects.exists())

    def test_faskes_belum_diverifikasi_diizinkan_kecuali_mode_ketat(self):
        self.assertEqual(self.faskes.scope_rumah_sakit, ScopeRumahSakit.BELUM_DIVERIFIKASI)
        self.buat_kredensial()

        with override_settings(KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI=False):
            with self.assertRaises(services.FaskesTidakEligible):
                self.buat_kredensial(periode=2027)
            self.faskes.scope_rumah_sakit = ScopeRumahSakit.RUMAH_SAKIT
            self.faskes.save()
            self.buat_kredensial(periode=2027)

    def test_model_clean_menolak_faskes_bukan_rumah_sakit_hanya_saat_dibuat(self):
        faskes = self.buat_faskes("K900", "KLINIK X", scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)
        with self.assertRaises(ValidationError):
            Kredensial(faskes=faskes, periode=2026).clean()

        # Kredensial lama tetap valid walau faskesnya kemudian ditandai bukan rumah sakit.
        kredensial = self.buat_kredensial()
        self.faskes.scope_rumah_sakit = ScopeRumahSakit.NON_RUMAH_SAKIT
        self.faskes.save()
        kredensial.refresh_from_db()
        kredensial.clean()

    def test_tandai_identitas_selesai_hanya_draft_ke_in_progress(self):
        kredensial = self.buat_kredensial()
        self.assertTrue(services.tandai_identitas_selesai(kredensial))
        self.assertEqual(kredensial.status, StatusKredensial.IN_PROGRESS)

        # Tidak berubah lagi, dan status yang lebih lanjut tidak dimundurkan atau dimajukan.
        self.assertFalse(services.tandai_identitas_selesai(kredensial))
        for status in (
            StatusKredensial.READY_FOR_EXPORT,
            StatusKredensial.WAITING_SIGNED_DOCUMENT,
            StatusKredensial.COMPLETED,
        ):
            kredensial.status = status
            self.assertFalse(services.tandai_identitas_selesai(kredensial))
            self.assertEqual(kredensial.status, status)


class DashboardViewTests(DataUjiMixin, TestCase):
    def test_dashboard_menampilkan_ringkasan_dan_tombol_buat_kredensial(self):
        Kredensial.objects.create(faskes=self.faskes, periode=2026)
        self.client.force_login(self.admin)

        response = self.client.get(reverse("kredensial:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("kredensial:baru"))
        self.assertContains(response, "Buat Kredensial Baru")
        self.assertContains(response, "RS Alfa")
        self.assertEqual(response.context["jumlah_kredensial"], 1)

    def test_dashboard_memakai_snapshot_bukan_master_saat_ini(self):
        Kredensial.objects.create(faskes=self.faskes, periode=2026)
        self.faskes.nama_faskes = "RS Nama Baru"
        self.faskes.save()
        self.client.force_login(self.admin)

        response = self.client.get(reverse("kredensial:dashboard"))

        self.assertContains(response, "RS Alfa")
        self.assertNotContains(response, "RS Nama Baru")


class KredensialBaruViewTests(DataUjiMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse("kredensial:baru")

    def test_form_menampilkan_wilayah_faskes_dan_kode_readonly(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        # Hanya ada satu wilayah sehingga langsung terpilih dan faskesnya tampil.
        self.assertEqual(response.context["form"]["wilayah"].value(), self.jakarta.pk)
        # Berjenjang: kantor cabang belum dipilih, jadi belum ada faskes yang ditawarkan dan kode masih kosong.
        self.assertNotContains(response, 'data-kode="K001"')
        self.assertContains(response, 'name="kantor"')
        self.assertContains(response, 'id="kode-faskes"')
        self.assertContains(response, "readonly")
        # Kode readonly dikirim hanya untuk diverifikasi server (harus sama dengan kode faskes terpilih).
        self.assertContains(response, 'name="kode_faskes"')
        self.assertEqual(response.context["form"]["periode"].value(), 2027)
        self.assertContains(response, 'name="periode"')
        self.assertContains(response, "readonly")

    def test_nama_faskes_ganda_dibedakan_dengan_kode(self):
        self.buat_faskes("K002", "RS Alfa")

        response = self.client.post(self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "periode": 1990})  # render ulang

        self.assertContains(response, 'data-kode="K001">RS Alfa (K001)</option>', html=False)
        self.assertContains(response, 'data-kode="K002">RS Alfa (K002)</option>', html=False)

    def test_label_kode_tidak_hilang_saat_faskes_kembarannya_ditandai_bukan_rs(self):
        # Dua faskes bernama sama dengan kode berbeda tetap dua pilihan terpisah (tanpa merge).
        kembar = self.buat_faskes("K002", "RS Alfa", scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)

        response = self.client.post(self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "periode": 1990})  # render ulang

        self.assertContains(response, 'data-kode="K001">RS Alfa (K001)</option>', html=False)
        self.assertNotContains(response, f'value="{kembar.pk}"')

    def test_faskes_bukan_rumah_sakit_tidak_ditampilkan_dan_ditolak_saat_submit(self):
        bukan = self.buat_faskes("K900", "KLINIK X", scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)

        response = self.client.get(self.url)
        self.assertNotContains(response, "KLINIK X")
        self.assertContains(response, "ditandai bukan rumah sakit")  # catatan cakupan

        response = self.client.post(self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": bukan.pk, "periode": 2026})
        self.assertEqual(response.status_code, 200)
        self.assertIn("faskes", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())

    def test_catatan_cakupan_menampilkan_jumlah_belum_diverifikasi(self):
        response = self.client.get(self.url)
        self.assertEqual(response.context["jumlah_belum_diverifikasi"], 1)
        self.assertContains(response, "belum diverifikasi")

    def test_submit_membuat_kredensial_draft(self):
        # Alur Tahap 2: setelah Buat Draft pengguna diarahkan ke halaman Identitas (sebelumnya ke detail).
        response = self.client.post(
            self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "kode_faskes": "K001", "periode": 2027}
        )

        kredensial = Kredensial.objects.get()
        self.assertRedirects(response, reverse("kredensial:identitas", args=[kredensial.pk]))
        self.assertEqual(kredensial.faskes, self.faskes)
        self.assertEqual(kredensial.periode, 2027)
        self.assertEqual(kredensial.status, StatusKredensial.DRAFT)
        self.assertEqual(kredensial.dibuat_oleh, self.admin)
        self.assertTrue(IdentitasPLKK.objects.filter(kredensial=kredensial).exists())
        self.assertTrue(IdentitasPemilik.objects.filter(kredensial=kredensial).exists())

    def test_faskes_dari_wilayah_lain_ditolak(self):
        lain = Wilayah.objects.create(nama="JAWA BARAT")
        faskes_lain = self.buat_faskes("K900", "RS Luar", wilayah=lain)

        response = self.client.post(
            self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": faskes_lain.pk, "periode": 2027}
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("faskes", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())

    def test_data_wajib_dan_periode_divalidasi(self):
        response = self.client.post(self.url, {"wilayah": "", "kantor": "", "faskes": "", "periode": 1990})

        errors = response.context["form"].errors
        self.assertEqual(set(errors), {"wilayah", "kantor", "faskes", "periode"})
        self.assertFalse(Kredensial.objects.exists())

    def test_faskes_dan_periode_yang_sudah_ada_menjadi_pengajuan_baru_tanpa_tautan_ke_kredensial_lama(self):
        ada = self.buat_kredensial(periode=2027)

        response = self.client.post(
            self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "periode": 2027},
            follow=True,
        )

        baru = Kredensial.objects.exclude(pk=ada.pk).get()
        self.assertEqual((baru.faskes_id, baru.periode, baru.versi), (self.faskes.pk, 2027, 2))
        self.assertRedirects(response, reverse("kredensial:identitas", args=[baru.pk]))
        self.assertContains(response, "pengajuan ke-2")
        self.assertNotContains(response, reverse("kredensial:detail", args=[ada.pk]))
        self.assertNotContains(response, "Pembuatan revisi belum tersedia")

    def test_kredensial_historis_tidak_menghalangi_dan_tidak_diubah_saat_membuat_2027(self):
        historis = Kredensial.objects.create(faskes=self.faskes, periode=2026, dibuat_oleh=self.admin)

        response = self.client.post(
            self.url, {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "periode": 2027}
        )

        draft_baru = Kredensial.objects.get(periode=2027)
        historis.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(historis.periode, 2026)
        self.assertEqual(draft_baru.periode, 2027)

    def test_detail_menampilkan_kode_dari_master_faskes(self):
        # Dibuat langsung (tanpa baris identitas) untuk memastikan detail tetap tampil.
        kredensial = Kredensial.objects.create(faskes=self.faskes, periode=2026, dibuat_oleh=self.admin)

        response = self.client.get(reverse("kredensial:detail", args=[kredensial.pk]))

        self.assertContains(response, "RS Alfa")
        self.assertContains(response, "K001")
        self.assertContains(response, "Draft")

    def test_kode_faskes_kiriman_yang_tidak_sesuai_ditolak(self):
        """Kode readonly diverifikasi server: kode palsu tidak membuat kredensial (dan tidak pernah dipakai sebagai kode)."""
        response = self.client.post(
            self.url,
            {"wilayah": self.jakarta.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "periode": 2026, "kode_faskes": "PALSU-1"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("kode_faskes", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())
