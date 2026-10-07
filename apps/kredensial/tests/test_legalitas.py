"""Aspek Legalitas: model 3-state, aturan dokumen (expired/verified), halaman & manipulasi POST.

Dokumen sintetis, storage temporary, ekstraktor palsu, dan HARI_INI tetap (2026-10-07).
"""

from datetime import timedelta
from unittest import mock

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.documents import services as dokumen_services
from apps.documents.models import JenisDokumen
from apps.documents.tests.fixtures import HARI_INI, DokumenTestMixin, teks_sip, unggah_pdf
from apps.kredensial import legalitas
from apps.kredensial.models import AspekLegalitas, JawabanLegalitas, Kredensial, StatusKredensial

from .base import IDENTITAS_LENGKAP

YA, TIDAK, BELUM = JawabanLegalitas.YA, JawabanLegalitas.TIDAK, JawabanLegalitas.BELUM_DIJAWAB
ITEM = AspekLegalitas.ITEM
BUTIR_TANPA_DOKUMEN = ITEM[2:]

PESAN_LANJUT = "Data Legalitas berhasil disimpan. Tahap SDM belum tersedia."
PESAN_DRAFT = "Draft legalitas berhasil disimpan."


def pesan(response):
    return [m.message for m in response.context["messages"]]


class LegalitasTestBase(DokumenTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.kredensial = self.buat_kredensial()
        self.url = reverse("kredensial:legalitas", args=[self.kredensial.pk])
        self.url_detail = reverse("kredensial:detail", args=[self.kredensial.pk])

    # --- dokumen -----------------------------------------------------------
    def dokumen(self, jenis=JenisDokumen.IZIN_OPERASIONAL, *, berakhir=None, verifikasi=True, tanpa_tanggal=False, teks=None):
        """Upload + ekstraksi (palsu) + opsional konfirmasi admin dengan tanggal berakhir `berakhir`."""
        self.ekstraktor.teks = teks or (teks_sip() if jenis == JenisDokumen.SIP else self.ekstraktor.teks)
        dok = dokumen_services.upload_dokumen(kredensial=self.kredensial, jenis=jenis, berkas=unggah_pdf(), oleh=self.admin)
        dokumen_services.proses_ekstraksi(dok)
        if verifikasi:
            data = {"nomor": "1/UJI/2025", "tanggal_berakhir": berakhir, "tanpa_tanggal_berakhir": tanpa_tanggal}
            if jenis == JenisDokumen.SIP:
                data["nama_dokter"] = "dr. Contoh Fiktif"
            dokumen_services.konfirmasi_dokumen(dok, data, oleh=self.admin)
        dok.refresh_from_db()
        return dok

    def izin_berlaku(self):
        return self.dokumen(berakhir=HARI_INI + timedelta(days=365))

    def sip_berlaku(self):
        return self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI + timedelta(days=365))

    # --- jawaban -----------------------------------------------------------
    def jawaban(self, **ubah):
        data = {nama: TIDAK for nama in ITEM}
        data.update(ubah)
        return data

    def kirim(self, aksi, jawaban=None, **kwargs):
        payload = {f"legalitas-{nama}": nilai for nama, nilai in (jawaban or {}).items() if nilai}
        if aksi:
            payload["aksi"] = aksi
        return self.client.post(self.url, payload, **kwargs)

    def aspek(self):
        return AspekLegalitas.objects.get(kredensial=self.kredensial)


class ModelAspekLegalitasTests(LegalitasTestBase):
    def test_tepat_8_butir_dengan_redaksi_formulir(self):
        self.assertEqual(
            [AspekLegalitas.label_item(nama) for nama in ITEM],
            [
                "Surat Izin Operasional",
                "Surat Izin Praktik (SIP)",
                "Nomor Pokok Wajib Pajak (NPWP)",
                "Pekerja terdaftar sebagai Peserta BPJS Ketenagakerjaan",
                "Memiliki dokter yang menjadi penanggung jawab pelayanan BPJS Ketenagakerjaan",
                "Merupakan jenis rumah sakit umum atau rumah sakit khusus",
                "Mampu memberikan layanan rehabilitasi medik dasar (layanan fisioterapi atau layanan okupasi terapi)",
                "Memiliki tenaga kesehatan berupa fisioterapis atau terapis okupasi",
            ],
        )

    def test_tiga_state_belum_dijawab_ya_tidak(self):
        self.assertEqual(JawabanLegalitas.values, ["BELUM_DIJAWAB", "YA", "TIDAK"])
        aspek = self.aspek()  # dibuat oleh services.buat_kredensial
        self.assertEqual(set(aspek.jawaban().values()), {BELUM})
        self.assertEqual(aspek.belum_dijawab(), list(ITEM))

        aspek.npwp, aspek.peserta_bpjs_ketenagakerjaan = YA, TIDAK
        aspek.save()
        aspek.refresh_from_db()
        self.assertEqual((aspek.npwp, aspek.peserta_bpjs_ketenagakerjaan, aspek.izin_operasional), (YA, TIDAK, BELUM))
        # Bukan BooleanField: "Tidak" dan "belum dijawab" tetap berbeda.
        self.assertEqual(AspekLegalitas._meta.get_field("npwp").get_internal_type(), "CharField")

    def test_database_menolak_nilai_di_luar_pilihan(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AspekLegalitas.objects.filter(kredensial=self.kredensial).update(npwp="MUNGKIN")

    def test_satu_kredensial_satu_aspek_legalitas(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AspekLegalitas.objects.create(kredensial=self.kredensial)


class AturanLegalitasTests(LegalitasTestBase):
    def valid(self, lengkap=True, **ubah):
        return legalitas.validasi_jawaban(self.jawaban(**ubah), self.kredensial, lengkap=lengkap)

    def test_lengkap_mewajibkan_8_keputusan(self):
        errors = legalitas.validasi_jawaban({}, self.kredensial, lengkap=True)
        self.assertEqual(set(errors), set(ITEM))
        self.assertEqual(legalitas.validasi_jawaban({}, self.kredensial, lengkap=False), {})

    def test_semua_tidak_selalu_valid_tanpa_dokumen(self):
        self.assertEqual(self.valid(), {})

    def test_izin_berakhir_di_masa_depan_ya_dapat_digunakan(self):
        self.izin_berlaku()
        self.assertEqual(self.valid(izin_operasional=YA), {})

    def test_izin_berakhir_hari_ini_masih_berlaku(self):
        self.dokumen(berakhir=HARI_INI)
        self.assertEqual(self.valid(izin_operasional=YA), {})

    def test_izin_kedaluwarsa_ya_ditolak_bahkan_untuk_draft(self):
        self.dokumen(berakhir=HARI_INI - timedelta(days=1))
        evaluasi = legalitas.evaluasi_izin_operasional(self.kredensial)

        self.assertTrue(evaluasi.ya_dilarang)
        for lengkap in (False, True):
            with self.subTest(lengkap=lengkap):
                errors = self.valid(lengkap=lengkap, izin_operasional=YA)
                self.assertEqual(list(errors), ["izin_operasional"])
                self.assertIn("kedaluwarsa", errors["izin_operasional"][0])
        self.assertEqual(self.valid(izin_operasional=TIDAK), {})

    def test_izin_belum_terverifikasi_tidak_dapat_menjadi_dasar_ya(self):
        # OCR menemukan tanggal berakhir di masa depan, tetapi admin belum konfirmasi.
        dok = self.dokumen(verifikasi=False)
        self.assertEqual(dok.ekstraksi_terakhir.field_terparsing["tanggal_berakhir"], "2030-12-31")

        errors = self.valid(izin_operasional=YA)

        self.assertIn("belum dikonfirmasi", errors["izin_operasional"][0])
        self.assertEqual(self.valid(lengkap=False, izin_operasional=YA), {})  # draft boleh

    def test_upload_saja_tanpa_dokumen_atau_ekstraksi_tidak_cukup(self):
        self.assertIn("Belum ada dokumen", self.valid(izin_operasional=YA)["izin_operasional"][0])
        dokumen_services.upload_dokumen(
            kredensial=self.kredensial, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf(), oleh=self.admin
        )
        self.assertIn("izin_operasional", self.valid(izin_operasional=YA))

    def test_hanya_dokumen_current_yang_dihitung(self):
        self.izin_berlaku()
        self.dokumen(verifikasi=False)  # upload ulang: izin terverifikasi lama tidak lagi current
        self.assertIn("izin_operasional", self.valid(izin_operasional=YA))

    def test_sip_kedaluwarsa_tidak_dapat_menjadi_dasar_ya(self):
        self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI - timedelta(days=1))
        errors = self.valid(surat_izin_praktik=YA)
        self.assertIn("kedaluwarsa", errors["surat_izin_praktik"][0])
        self.assertEqual(self.valid(lengkap=False, surat_izin_praktik=YA), {})  # draft: hanya izin yang dilarang mutlak

    def test_minimal_satu_sip_terverifikasi_dan_berlaku_cukup(self):
        self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI - timedelta(days=30))
        self.dokumen(JenisDokumen.SIP, verifikasi=False)
        self.assertIn("surat_izin_praktik", self.valid(surat_izin_praktik=YA))
        self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI)
        self.assertEqual(self.valid(surat_izin_praktik=YA), {})

    def test_sip_tanpa_tanggal_berakhir_harus_dinyatakan_admin(self):
        self.dokumen(JenisDokumen.SIP, tanpa_tanggal=True)
        self.assertEqual(self.valid(surat_izin_praktik=YA), {})

    def test_status_kedaluwarsa_dihitung_terhadap_tanggal_hari_ini(self):
        self.dokumen(berakhir=HARI_INI)
        self.assertEqual(self.valid(izin_operasional=YA), {})
        besok = HARI_INI + timedelta(days=1)
        with mock.patch("apps.documents.masa_berlaku.hari_ini", return_value=besok):
            self.assertIn("izin_operasional", self.valid(izin_operasional=YA))

    def test_simpan_legalitas_menolak_langsung_di_service(self):
        self.dokumen(berakhir=HARI_INI - timedelta(days=1))
        with self.assertRaises(legalitas.LegalitasTidakValid):
            legalitas.simpan_legalitas(self.kredensial, self.jawaban(izin_operasional=YA), oleh=self.admin, lengkap=False)
        self.assertEqual(self.aspek().izin_operasional, BELUM)


class HalamanLegalitasTests(LegalitasTestBase):
    def test_halaman_menampilkan_8_butir_ya_tidak_dan_stepper(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A. Aspek Legalitas")
        for nama in ITEM:
            self.assertContains(response, AspekLegalitas.label_item(nama))
            self.assertContains(response, f'name="legalitas-{nama}"', count=2)  # Ya + Tidak
            self.assertContains(response, f'name="legalitas-{nama}" value="YA" form="form-legalitas"')
        langkah = response.context["langkah"]
        self.assertEqual([l["aktif"] for l in langkah], [False, True, False, False, False, False])
        self.assertEqual([l["tersedia"] for l in langkah], [True, True, False, False, False, False])
        self.assertContains(response, 'aria-current="step"', count=1)
        self.assertContains(response, "Belum tersedia", count=4)
        self.assertContains(response, "Upload Surat Izin Operasional")
        self.assertContains(response, "Upload SIP")
        self.assertContains(response, 'enctype="multipart/form-data"', count=2)

    def test_stepper_identitas_lengkap_bertanda_centang(self):
        self.client.post(reverse("kredensial:identitas", args=[self.kredensial.pk]), {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP})
        response = self.client.get(self.url)
        self.assertTrue(response.context["langkah"][0]["selesai"])
        self.assertContains(response, "&#10003;", count=1)

    def test_butir_3_8_tidak_diisi_otomatis_dari_identitas(self):
        self.client.post(reverse("kredensial:identitas", args=[self.kredensial.pk]), {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP})

        response = self.client.get(self.url)

        self.assertEqual(set(self.aspek().jawaban().values()), {BELUM})
        self.assertNotContains(response, "checked")
        # Data identitas hanya tampil sebagai referensi.
        self.assertContains(response, "NPWP pada Identitas: <strong>01.234.567.8-901.000</strong>")
        self.assertContains(response, "Dokter penanggung jawab pada Identitas: <strong>dr. Contoh Satu</strong>")
        self.assertContains(response, "Jenis pada Identitas: <strong>Rumah sakit umum</strong>")
        self.assertContains(response, "keputusan butir ini tetap dipilih manual", count=3)

    def test_ya_dinonaktifkan_di_ui_untuk_izin_kedaluwarsa(self):
        self.dokumen(berakhir=HARI_INI - timedelta(days=1))
        AspekLegalitas.objects.filter(kredensial=self.kredensial).update(izin_operasional=YA)  # tersimpan sebelum expired

        response = self.client.get(self.url)

        self.assertContains(
            response,
            '<input type="radio" name="legalitas-izin_operasional" value="YA" form="form-legalitas" '
            'id="id_legalitas-izin_operasional_0" disabled>',
            html=False,
        )
        self.assertContains(response, "Jawaban Ya yang tersimpan tidak lagi didukung dokumen")
        self.assertContains(response, "Kedaluwarsa")
        # SIP tetap dapat dipilih Ya (aturan dokumen SIP dicek saat Simpan & Lanjutkan).
        self.assertNotContains(response, 'name="legalitas-surat_izin_praktik" value="YA" form="form-legalitas" id="id_legalitas-surat_izin_praktik_0" disabled')

    def test_kredensial_terkunci_dialihkan_ke_detail(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.COMPLETED)
        for response in (self.client.get(self.url), self.kirim("simpan_lanjut", self.jawaban())):
            self.assertRedirects(response, self.url_detail)
        self.assertEqual(set(self.aspek().jawaban().values()), {BELUM})

    def test_akses_anonim_dialihkan_ke_login(self):
        self.client.logout()
        response = self.kirim("simpan_lanjut", self.jawaban())
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={self.url}", fetch_redirect_response=False)
        self.assertEqual(set(self.aspek().jawaban().values()), {BELUM})


class SimpanDraftLegalitasTests(LegalitasTestBase):
    def test_draft_tidak_lengkap_tanpa_dokumen_boleh(self):
        response = self.kirim("simpan_draft", {"npwp": YA, "izin_operasional": TIDAK}, follow=True)

        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(pesan(response), [PESAN_DRAFT])
        aspek = self.aspek()
        self.assertEqual((aspek.npwp, aspek.izin_operasional, aspek.surat_izin_praktik), (YA, TIDAK, BELUM))
        self.assertEqual(aspek.diperbarui_oleh, self.admin)
        self.assertContains(response, 'value="YA" form="form-legalitas" id="id_legalitas-npwp_0" checked')

    def test_draft_ya_dengan_dokumen_belum_verified_boleh(self):
        self.dokumen(verifikasi=False)
        self.assertRedirects(self.kirim("simpan_draft", {"izin_operasional": YA}), self.url)
        self.assertEqual(self.aspek().izin_operasional, YA)

    def test_draft_tidak_mengubah_status_kredensial(self):
        self.kirim("simpan_draft", self.jawaban())
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.DRAFT)

    def test_mengosongkan_pilihan_kembali_belum_dijawab(self):
        self.kirim("simpan_draft", {"npwp": YA})
        self.kirim("simpan_draft", {})
        self.assertEqual(self.aspek().npwp, BELUM)

    def test_nilai_di_luar_ya_tidak_ditolak(self):
        for nilai in ("MUNGKIN", "BELUM_DIJAWAB", "ya"):
            with self.subTest(nilai=nilai):
                response = self.kirim("simpan_draft", {"npwp": nilai})
                self.assertEqual(response.status_code, 200)
                self.assertIn("npwp", response.context["form"].errors)
        self.assertEqual(self.aspek().npwp, BELUM)


class SimpanLanjutkanLegalitasTests(LegalitasTestBase):
    def test_mewajibkan_8_keputusan_dengan_error_per_butir(self):
        response = self.kirim("simpan_lanjut", {"npwp": YA})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context["form"].errors), set(ITEM) - {"npwp"})
        self.assertContains(response, "Pilih Ya atau Tidak.", count=7)
        self.assertIn("Legalitas belum disimpan", pesan(response)[0])
        self.assertEqual(self.aspek().npwp, BELUM)  # tidak ada yang tersimpan sebagian

    def test_lolos_kembali_ke_detail_dan_status_tetap_in_progress(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        self.izin_berlaku()
        self.sip_berlaku()

        response = self.kirim(
            "simpan_lanjut", self.jawaban(izin_operasional=YA, surat_izin_praktik=YA, npwp=YA), follow=True
        )

        self.assertEqual(response.redirect_chain, [(self.url_detail, 302)])
        self.assertEqual(pesan(response), [PESAN_LANJUT])
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        aspek = self.aspek()
        self.assertEqual((aspek.izin_operasional, aspek.surat_izin_praktik, aspek.npwp, aspek.tenaga_fisioterapis_atau_terapis_okupasi), (YA, YA, YA, TIDAK))
        self.assertTrue(response.context["langkah"][1]["selesai"])
        self.assertContains(response, "Ubah Legalitas")
        self.assertContains(response, "Berlaku sampai")

    def test_izin_ya_dengan_tanggal_berakhir_hari_ini_lolos(self):
        self.dokumen(berakhir=HARI_INI)
        self.assertRedirects(self.kirim("simpan_lanjut", self.jawaban(izin_operasional=YA)), self.url_detail)

    def test_izin_ya_tanpa_dokumen_terverifikasi_ditolak(self):
        self.dokumen(verifikasi=False)

        response = self.kirim("simpan_lanjut", self.jawaban(izin_operasional=YA))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["form"].errors), ["izin_operasional"])
        self.assertContains(response, "belum dikonfirmasi admin")
        self.assertEqual(self.aspek().izin_operasional, BELUM)

    def test_sip_ya_dengan_sip_kedaluwarsa_ditolak(self):
        self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI - timedelta(days=1))
        response = self.kirim("simpan_lanjut", self.jawaban(surat_izin_praktik=YA))
        self.assertEqual(list(response.context["form"].errors), ["surat_izin_praktik"])
        self.assertEqual(self.aspek().surat_izin_praktik, BELUM)


class ManipulasiPostLegalitasTests(LegalitasTestBase):
    def test_post_ya_untuk_izin_kedaluwarsa_ditolak_backend(self):
        self.dokumen(berakhir=HARI_INI - timedelta(days=1))

        for aksi in ("simpan_draft", "simpan_lanjut"):
            with self.subTest(aksi=aksi):
                response = self.kirim(aksi, self.jawaban(izin_operasional=YA))
                self.assertEqual(response.status_code, 200)
                self.assertIn("kedaluwarsa", response.context["form"].errors["izin_operasional"][0])
        self.assertEqual(self.aspek().izin_operasional, BELUM)

        self.assertRedirects(self.kirim("simpan_lanjut", self.jawaban(izin_operasional=TIDAK)), self.url_detail)
        self.assertEqual(self.aspek().izin_operasional, TIDAK)

    def test_field_tambahan_tidak_dapat_mengubah_kredensial_lain_atau_status(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        payload = {
            **{f"legalitas-{n}": v for n, v in self.jawaban(npwp=YA).items()},
            "aksi": "simpan_lanjut",
            "kredensial": lain.pk,
            "legalitas-kredensial": lain.pk,
            "status": "COMPLETED",
            "legalitas-diperbarui_oleh": 999,
        }

        self.assertRedirects(self.client.post(self.url, payload), self.url_detail)

        self.assertEqual(self.aspek().npwp, YA)
        self.assertEqual(AspekLegalitas.objects.get(kredensial=lain).npwp, BELUM)
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.DRAFT)
        self.assertEqual(self.aspek().diperbarui_oleh, self.admin)


class DetailLegalitasTests(LegalitasTestBase):
    def test_detail_menampilkan_ringkasan_dan_peringatan_jawaban_tidak_berlaku(self):
        self.dokumen(berakhir=HARI_INI - timedelta(days=1))
        AspekLegalitas.objects.filter(kredensial=self.kredensial).update(izin_operasional=YA)

        response = self.client.get(self.url_detail)

        self.assertContains(response, "Aspek Legalitas")
        self.assertContains(response, "Isi Legalitas")
        self.assertContains(response, "Jawaban Ya tidak lagi didukung dokumen")
        self.assertContains(response, "Belum dijawab", count=7)
        self.assertFalse(response.context["langkah"][1]["selesai"])
