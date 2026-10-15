"""HasilEkstraksi (raw OCR) dan VerifikasiDokumen bersifat append-only dari application layer."""

from datetime import date

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.documents import services
from apps.documents.models import (
    AppendOnlyError,
    Dokumen,
    HasilEkstraksi,
    JenisDokumen,
    MetodeEkstraksi,
    StatusEkstraksi,
    VerifikasiDokumen,
)
from apps.kredensial.models import Kredensial

from .fixtures import DokumenTestMixin, teks_izin, unggah_pdf


class AppendOnlyTestBase(DokumenTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.kredensial = self.buat_kredensial()
        self.dokumen = services.upload_dokumen(
            kredensial=self.kredensial, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf(), oleh=self.admin
        )
        self.hasil = services.proses_ekstraksi(self.dokumen)
        self.verifikasi = services.konfirmasi_dokumen(
            self.dokumen, {"nomor": "1/IO/2025", "tanggal_berakhir": date(2030, 12, 31)}, oleh=self.admin
        )

    def hasil_di_db(self):
        return HasilEkstraksi.objects.values().get(pk=self.hasil.pk)


class HasilEkstraksiAppendOnlyTests(AppendOnlyTestBase):
    def test_save_pada_record_existing_ditolak(self):
        sebelum = self.hasil_di_db()
        hasil = HasilEkstraksi.objects.get(pk=self.hasil.pk)
        hasil.teks_mentah = "DIUBAH"

        with self.assertRaises(AppendOnlyError):
            hasil.save()
        with self.assertRaises(AppendOnlyError):
            hasil.save(update_fields=["teks_mentah"])

        self.assertEqual(self.hasil_di_db(), sebelum)

    def test_error_append_only_tetap_value_error(self):
        # Kode lama yang menangkap ValueError tetap bekerja.
        self.assertTrue(issubclass(AppendOnlyError, ValueError))

    def test_queryset_update_ditolak(self):
        sebelum = self.hasil_di_db()

        for qs in (
            HasilEkstraksi.objects.filter(pk=self.hasil.pk),
            HasilEkstraksi.objects.all(),
            HasilEkstraksi.objects.filter(dokumen=self.dokumen),
        ):
            with self.assertRaises(AppendOnlyError):
                qs.update(teks_mentah="bypass", field_terparsing={})

        self.assertEqual(self.hasil_di_db(), sebelum)

    def test_bulk_update_ditolak(self):
        sebelum = self.hasil_di_db()
        hasil = HasilEkstraksi.objects.get(pk=self.hasil.pk)
        hasil.teks_mentah = "bypass"

        with self.assertRaises(AppendOnlyError):
            HasilEkstraksi.objects.bulk_update([hasil], ["teks_mentah"])

        self.assertEqual(self.hasil_di_db(), sebelum)

    def test_upsert_ditolak(self):
        sebelum = self.hasil_di_db()
        with self.assertRaises(AppendOnlyError):
            HasilEkstraksi.objects.update_or_create(pk=self.hasil.pk, defaults={"teks_mentah": "bypass"})
        with self.assertRaises(AppendOnlyError):
            HasilEkstraksi.objects.bulk_create(
                [HasilEkstraksi(pk=self.hasil.pk, dokumen=self.dokumen, status="GAGAL", metode="TIDAK_ADA")],
                update_conflicts=True,
                update_fields=["status"],
                unique_fields=["id"],
            )
        self.assertEqual(self.hasil_di_db(), sebelum)

    def test_instance_baru_dengan_pk_lama_tidak_menimpa_baris_existing(self):
        sebelum = self.hasil_di_db()
        penimpa = HasilEkstraksi(
            pk=self.hasil.pk,
            dokumen=self.dokumen,
            status=StatusEkstraksi.GAGAL,
            metode=MetodeEkstraksi.TIDAK_ADA,
            teks_mentah="MENIMPA",
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            penimpa.save()

        self.assertEqual(self.hasil_di_db(), sebelum)

    def test_hapus_langsung_ditolak(self):
        hasil = HasilEkstraksi.objects.get(pk=self.hasil.pk)

        with self.assertRaises(AppendOnlyError):
            hasil.delete()
        with self.assertRaises(AppendOnlyError):
            HasilEkstraksi.objects.filter(pk=self.hasil.pk).delete()
        with self.assertRaises(AppendOnlyError):
            HasilEkstraksi.objects.all().delete()

        self.assertTrue(HasilEkstraksi.objects.filter(pk=self.hasil.pk).exists())

    def test_create_dan_bulk_create_baris_baru_tetap_bekerja(self):
        sebelum = self.hasil_di_db()

        baru = HasilEkstraksi.objects.create(
            dokumen=self.dokumen, status=StatusEkstraksi.GAGAL, metode=MetodeEkstraksi.TIDAK_ADA, pesan="uji"
        )
        lainnya = HasilEkstraksi.objects.bulk_create(
            [
                HasilEkstraksi(dokumen=self.dokumen, status=StatusEkstraksi.GAGAL, metode=MetodeEkstraksi.TIDAK_ADA),
                HasilEkstraksi(dokumen=self.dokumen, status=StatusEkstraksi.GAGAL, metode=MetodeEkstraksi.TIDAK_ADA),
            ]
        )
        obj, dibuat = HasilEkstraksi.objects.get_or_create(
            dokumen=self.dokumen, status=StatusEkstraksi.GAGAL, metode=MetodeEkstraksi.TIDAK_ADA, pesan="get-or-create"
        )

        self.assertEqual(HasilEkstraksi.objects.count(), 1 + 1 + len(lainnya) + 1)
        self.assertTrue(dibuat and baru.pk != self.hasil.pk and obj.pk not in (baru.pk, self.hasil.pk))
        self.assertEqual(self.hasil_di_db(), sebelum)  # baris lama tidak tersentuh

    def test_ekstraksi_ulang_membuat_baris_baru_bukan_menimpa(self):
        teks_awal = self.hasil.teks_mentah
        # Dokumen sudah VERIFIED -> ekstraksi ulang ditolak; pakai dokumen lain yang belum verified.
        dokumen2 = services.upload_dokumen(
            kredensial=self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta")),
            jenis=JenisDokumen.IZIN_OPERASIONAL,
            berkas=unggah_pdf(),
            oleh=self.admin,
        )
        pertama = services.proses_ekstraksi(dokumen2)
        self.ekstraktor.teks = teks_izin(nomor="503/9999/IO/UJI/2025")
        kedua = services.proses_ekstraksi(dokumen2)

        self.assertNotEqual(pertama.pk, kedua.pk)
        self.assertEqual(HasilEkstraksi.objects.filter(dokumen=dokumen2).count(), 2)
        self.assertEqual(HasilEkstraksi.objects.get(pk=pertama.pk).teks_mentah, teks_izin())
        self.assertEqual(HasilEkstraksi.objects.get(pk=self.hasil.pk).teks_mentah, teks_awal)


class VerifikasiTidakMengubahRawTests(AppendOnlyTestBase):
    def test_konfirmasi_dan_konfirmasi_ulang_tidak_mengubah_raw_extraction(self):
        sebelum = self.hasil_di_db()
        jumlah_hasil = HasilEkstraksi.objects.count()

        services.konfirmasi_dokumen(
            self.dokumen, {"nomor": "KOREKSI-2", "tanggal_berakhir": date(2031, 5, 5)}, oleh=self.admin
        )

        self.assertEqual(self.hasil_di_db(), sebelum)  # termasuk updated_at & field_terparsing
        self.assertEqual(HasilEkstraksi.objects.count(), jumlah_hasil)
        self.assertEqual(VerifikasiDokumen.objects.filter(dokumen=self.dokumen).count(), 2)  # koreksi = baris baru
        self.assertEqual(self.dokumen.verifikasi_terakhir.nomor, "KOREKSI-2")

    def test_verifikasi_dokumen_juga_append_only(self):
        sebelum = VerifikasiDokumen.objects.values().get(pk=self.verifikasi.pk)
        verifikasi = VerifikasiDokumen.objects.get(pk=self.verifikasi.pk)
        verifikasi.nomor = "DIUBAH"

        with self.assertRaises(AppendOnlyError):
            verifikasi.save()
        with self.assertRaises(AppendOnlyError):
            VerifikasiDokumen.objects.filter(pk=self.verifikasi.pk).update(nomor="bypass")
        with self.assertRaises(AppendOnlyError):
            VerifikasiDokumen.objects.bulk_update([verifikasi], ["nomor"])
        with self.assertRaises(AppendOnlyError):
            verifikasi.delete()
        with self.assertRaises(AppendOnlyError):
            VerifikasiDokumen.objects.all().delete()

        self.assertEqual(VerifikasiDokumen.objects.values().get(pk=self.verifikasi.pk), sebelum)

    def test_verifikasi_tetap_dapat_dibuat(self):
        baru = VerifikasiDokumen.objects.create(
            dokumen=self.dokumen, nomor="LANGSUNG", tanggal_berakhir=date(2032, 1, 1)
        )
        self.assertEqual(VerifikasiDokumen.objects.get(pk=baru.pk).nomor, "LANGSUNG")


@override_settings(ROOT_URLCONF="apps.core.tests.urls_admin")
class HapusLewatAdminUITests(AppendOnlyTestBase):
    """Penghapusan lewat admin/UI sudah terlarang oleh desain; dibuktikan di sini."""

    def setUp(self):
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("super", password="x"))

    def test_hapus_hasil_verifikasi_dan_dokumen_dari_admin_ditolak(self):
        for model, obj in (
            (HasilEkstraksi, self.hasil),
            (VerifikasiDokumen, self.verifikasi),
            (Dokumen, self.dokumen),
        ):
            nama = model._meta.model_name
            with self.subTest(model=nama):
                url = reverse(f"admin:documents_{nama}_delete", args=[obj.pk])
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)
        self.assertTrue(HasilEkstraksi.objects.exists() and VerifikasiDokumen.objects.exists())

    def test_aksi_hapus_massal_tidak_tersedia_di_daftar_admin(self):
        for nama in ("hasilekstraksi", "verifikasidokumen", "dokumen"):
            with self.subTest(model=nama):
                response = self.client.get(reverse(f"admin:documents_{nama}_changelist"))
                self.assertNotContains(response, "delete_selected")

    def test_kredensial_yang_memiliki_dokumen_tidak_dapat_dihapus_dari_admin(self):
        # Menghapus kredensial akan menghapus berantai dokumen & hasil ekstraksinya: Django memblokirnya
        # karena admin dokumen tidak mengizinkan penghapusan.
        url = reverse("admin:kredensial_kredensial_delete", args=[self.kredensial.pk])
        self.assertEqual(self.client.get(url).status_code, 200)  # halaman konfirmasi menampilkan peringatan

        self.client.post(url, {"post": "yes"})

        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertTrue(HasilEkstraksi.objects.filter(pk=self.hasil.pk).exists())
        self.assertTrue(Dokumen.objects.filter(pk=self.dokumen.pk).exists())
