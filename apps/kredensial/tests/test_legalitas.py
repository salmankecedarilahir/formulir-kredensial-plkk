"""Aspek Legalitas: model 3-state, aturan dokumen (expired/verified), halaman & manipulasi POST.

Dokumen sintetis, storage temporary, ekstraktor palsu, dan HARI_INI tetap (2026-10-07).
"""

from datetime import timedelta
from unittest import mock

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.documents import services as dokumen_services
from apps.documents.masa_berlaku import StatusBerlaku
from apps.documents.models import JenisDokumen, StatusDokumen, StatusVerifikasi, VerifikasiDokumen
from apps.documents.tests.fixtures import (
    HARI_INI,
    TEKS_DURASI_DENGAN_DASAR,
    TEKS_DURASI_TANPA_DASAR,
    DokumenTestMixin,
    teks_sip,
    unggah_bukti,
    unggah_pdf,
)
from apps.kredensial import legalitas
from apps.kredensial.models import AspekLegalitas, JawabanLegalitas, Kredensial, StatusKredensial

from .base import IDENTITAS_LENGKAP

YA, TIDAK, BELUM = JawabanLegalitas.YA, JawabanLegalitas.TIDAK, JawabanLegalitas.BELUM_DIJAWAB
ITEM = AspekLegalitas.ITEM
BUTIR_TANPA_DOKUMEN = ITEM[2:]

PESAN_LANJUT = "Data Legalitas berhasil disimpan. Lanjutkan pengisian Aspek SDM."
PESAN_DRAFT = "Draft legalitas berhasil disimpan."


def pesan(response):
    return [m.message for m in response.context["messages"]]


class LegalitasTestBase(DokumenTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.sip_per_dokumen()  # aturan SIP per dokumen; alur Rekap SIP diuji di apps/sdm/tests/test_rekap_sip.py
        self.client.force_login(self.admin)
        self.kredensial = self.buat_kredensial()
        self.url = reverse("kredensial:legalitas", args=[self.kredensial.pk])
        self.url_detail = reverse("kredensial:detail", args=[self.kredensial.pk])
        self.url_sdm = reverse("sdm:sdm", args=[self.kredensial.pk])  # tujuan Simpan & Lanjutkan sejak Tahap 4

    # --- dokumen -----------------------------------------------------------
    def dokumen(self, jenis=JenisDokumen.IZIN_OPERASIONAL, *, berakhir=None, verifikasi=True, teks=None):
        """Upload + ekstraksi (palsu; SIP tanpa OCR = lampiran) + opsional konfirmasi admin dengan tanggal `berakhir`."""
        self.ekstraktor.teks = teks or (teks_sip() if jenis == JenisDokumen.SIP else self.ekstraktor.teks)
        dok = dokumen_services.upload_dokumen(kredensial=self.kredensial, jenis=jenis, berkas=unggah_pdf(), oleh=self.admin)
        if jenis != JenisDokumen.SIP:  # OCR SIP ditiadakan: Nomor dan tanggal berakhir diisi petugas lalu dikonfirmasi
            dokumen_services.proses_ekstraksi(dok)
        if verifikasi:
            data = {"nomor": "1/UJI/2025", "tanggal_berakhir": berakhir}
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
        # SIP yang sudah diketahui VERIFIED kedaluwarsa: YA ditolak juga pada Save Draft.
        errors = self.valid(lengkap=False, surat_izin_praktik=YA)
        self.assertIn("kedaluwarsa", errors["surat_izin_praktik"][0])
        self.assertTrue(legalitas.evaluasi_sip(self.kredensial).ya_dilarang)

    def test_minimal_satu_sip_terverifikasi_dan_berlaku_cukup(self):
        self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI - timedelta(days=30))
        self.dokumen(JenisDokumen.SIP, verifikasi=False)
        self.assertIn("surat_izin_praktik", self.valid(surat_izin_praktik=YA))
        self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI)
        self.assertEqual(self.valid(surat_izin_praktik=YA), {})

    def test_sip_tanpa_tanggal_berakhir_tidak_dapat_menjadi_dasar_ya(self):
        sip = self.dokumen(JenisDokumen.SIP, verifikasi=False, teks="Nomor SIP : 1/SIP/2024\nNama : dr. Uji")
        self.assertIsNone(sip.ekstraksi_terakhir)  # SIP tanpa OCR: tidak ada hasil baca
        with self.assertRaises(dokumen_services.DokumenError):  # admin tidak dapat konfirmasi tanpa tanggal
            dokumen_services.konfirmasi_dokumen(
                sip, {"nama_dokter": "dr. Uji", "nomor": "1/SIP/2024", "tanggal_berakhir": None}, oleh=self.admin
            )

        errors = self.valid(surat_izin_praktik=YA)

        self.assertIn("surat_izin_praktik", errors)
        self.assertIn("Belum ada SIP yang dikonfirmasi admin", errors["surat_izin_praktik"][0])

    def test_data_lama_verified_tanpa_tanggal_tetap_tidak_dapat_menjadi_dasar_ya(self):
        # Mensimulasikan data sebelum revisi (konfirmasi SIP tanpa tanggal berakhir).
        sip = self.dokumen(JenisDokumen.SIP, verifikasi=False)
        VerifikasiDokumen.objects.create(dokumen=sip, nomor="1/SIP", nama_dokter="dr. Uji", tanggal_berakhir=None)
        sip.status_verifikasi = StatusVerifikasi.VERIFIED
        sip.save()

        self.assertEqual(sip.status_berlaku(), StatusBerlaku.BELUM_DIPASTIKAN)
        self.assertEqual(sip.status_dokumen(), StatusDokumen.NEEDS_REVIEW)
        self.assertIn("surat_izin_praktik", self.valid(surat_izin_praktik=YA))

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
        self.assertEqual([l["tersedia"] for l in langkah], [True] * 6)  # Tahap 7: Review tersedia
        self.assertContains(response, 'aria-current="step"', count=1)
        self.assertNotContains(response, "Belum tersedia")
        self.assertContains(response, "Upload Surat Izin Operasional")
        self.assertContains(response, "Upload SIP")
        # Upload Izin Operasional + SIP, bukti NPWP / BPJS Ketenagakerjaan, dan lampiran Panduan Praktik Klinis (butir 6);
        # tiga terakhir tampil saat butir terkait dijawab Ya.
        self.assertContains(response, 'enctype="multipart/form-data"', count=5)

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
        # Catatan "Referensi" data Identitas sudah dihapus dari halaman Legalitas (hanya noise).
        self.assertNotContains(response, "Referensi")
        self.assertNotContains(response, "NPWP pada Identitas")
        self.assertNotContains(response, "Dokter penanggung jawab pada Identitas")
        self.assertNotContains(response, "Jenis pada Identitas")
        self.assertNotContains(response, "keputusan butir ini tetap dipilih manual")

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
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        for response in (self.client.get(self.url), self.kirim("simpan_lanjut", self.jawaban())):
            self.assertRedirects(response, self.url_detail)
        self.assertEqual(set(self.aspek().jawaban().values()), {BELUM})

    def test_akses_tanpa_login_bisa_menyimpan(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.kirim("simpan_draft", self.jawaban())
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("login", response.url)
        self.assertEqual(self.aspek().diperbarui_oleh, get_system_actor())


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

    def test_lolos_lanjut_ke_sdm_dan_status_tetap_in_progress(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        self.izin_berlaku()
        self.sip_berlaku()
        unggah_bukti(self.kredensial, JenisDokumen.NPWP, oleh=self.admin)  # NPWP Ya wajib disertai file NPWP

        response = self.kirim(
            "simpan_lanjut", self.jawaban(izin_operasional=YA, surat_izin_praktik=YA, npwp=YA), follow=True
        )

        self.assertEqual(response.redirect_chain, [(self.url_sdm, 302)])
        self.assertEqual(pesan(response), [PESAN_LANJUT])
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        aspek = self.aspek()
        self.assertEqual((aspek.izin_operasional, aspek.surat_izin_praktik, aspek.npwp, aspek.tenaga_fisioterapis_atau_terapis_okupasi), (YA, YA, YA, TIDAK))
        self.assertTrue(response.context["langkah"][1]["selesai"])
        detail = self.client.get(self.url_detail)
        self.assertContains(detail, "Ubah Legalitas")
        self.assertContains(detail, "Berlaku sampai")

    def test_izin_ya_dengan_tanggal_berakhir_hari_ini_lolos(self):
        self.dokumen(berakhir=HARI_INI)
        self.assertRedirects(self.kirim("simpan_lanjut", self.jawaban(izin_operasional=YA)), self.url_sdm)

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

        self.assertRedirects(self.kirim("simpan_lanjut", self.jawaban(izin_operasional=TIDAK)), self.url_sdm)
        self.assertEqual(self.aspek().izin_operasional, TIDAK)

    def test_post_ya_untuk_sip_tanpa_tanggal_berakhir_ditolak_backend(self):
        self.dokumen(JenisDokumen.SIP, verifikasi=False, teks="Nomor SIP : 1/SIP/2024\nNama : dr. Uji")
        payload = self.jawaban(surat_izin_praktik=YA)

        response = self.kirim("simpan_lanjut", payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["form"].errors), ["surat_izin_praktik"])
        self.assertEqual(self.aspek().surat_izin_praktik, BELUM)
        with self.assertRaises(legalitas.LegalitasTidakValid):  # lapis service, tanpa form/UI
            legalitas.simpan_legalitas(self.kredensial, payload, oleh=self.admin, lengkap=True)
        self.assertEqual(self.aspek().surat_izin_praktik, BELUM)

    def test_field_tambahan_tidak_dapat_mengubah_kredensial_lain_atau_status(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        unggah_bukti(self.kredensial, JenisDokumen.NPWP, oleh=self.admin)  # NPWP Ya wajib disertai file NPWP
        payload = {
            **{f"legalitas-{n}": v for n, v in self.jawaban(npwp=YA).items()},
            "aksi": "simpan_lanjut",
            "kredensial": lain.pk,
            "legalitas-kredensial": lain.pk,
            "status": "COMPLETED",
            "legalitas-diperbarui_oleh": 999,
        }

        self.assertRedirects(self.client.post(self.url, payload), self.url_sdm)

        self.assertEqual(self.aspek().npwp, YA)
        self.assertEqual(AspekLegalitas.objects.get(kredensial=lain).npwp, BELUM)
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.DRAFT)
        self.assertEqual(self.aspek().diperbarui_oleh, self.admin)


class InfoDurasiLegalitasTests(LegalitasTestBase):
    """Durasi + tanggal dasar yang terdeteksi hanya informasi: tidak pernah menjadi dasar YA sebelum admin
    mengonfirmasi tanggal berakhir final."""

    def test_durasi_dan_tanggal_dasar_tanpa_konfirmasi_tidak_dapat_menjadi_dasar_ya_saat_finalisasi(self):
        izin = self.dokumen(verifikasi=False, teks=TEKS_DURASI_DENGAN_DASAR)
        info = izin.ekstraksi_terakhir.field_terparsing["info_durasi"]
        self.assertEqual(info["durasi_terdeteksi"], {"nilai": 5, "satuan": "tahun"})
        self.assertIsNone(izin.ekstraksi_terakhir.field_terparsing["tanggal_berakhir"])

        response = self.kirim("simpan_lanjut", self.jawaban(izin_operasional=YA))

        self.assertEqual(response.status_code, 200)
        self.assertIn("belum dikonfirmasi", response.context["form"].errors["izin_operasional"][0])
        self.assertEqual(self.aspek().izin_operasional, BELUM)

    def test_durasi_tanpa_tanggal_dasar_tidak_dapat_menjadi_dasar_ya_saat_finalisasi(self):
        self.dokumen(verifikasi=False, teks=TEKS_DURASI_TANPA_DASAR)
        response = self.kirim("simpan_lanjut", self.jawaban(izin_operasional=YA))
        self.assertIn("izin_operasional", response.context["form"].errors)

    def test_setelah_admin_mengonfirmasi_tanggal_final_yang_masih_berlaku_ya_dapat_digunakan(self):
        izin = self.dokumen(verifikasi=False, teks=TEKS_DURASI_DENGAN_DASAR)
        dokumen_services.konfirmasi_dokumen(
            izin, {"nomor": "503/0002/IO/UJI/2023", "tanggal_berakhir": HARI_INI + timedelta(days=30)}, oleh=self.admin
        )

        self.assertRedirects(self.kirim("simpan_lanjut", self.jawaban(izin_operasional=YA)), self.url_sdm)
        self.assertEqual(self.aspek().izin_operasional, YA)

    def test_tanggal_final_yang_sudah_lewat_tetap_kedaluwarsa_bahkan_pada_draft(self):
        izin = self.dokumen(verifikasi=False, teks=TEKS_DURASI_DENGAN_DASAR)
        dokumen_services.konfirmasi_dokumen(
            izin, {"nomor": "503/0002/IO/UJI/2023", "tanggal_berakhir": HARI_INI - timedelta(days=1)}, oleh=self.admin
        )
        response = self.kirim("simpan_draft", self.jawaban(izin_operasional=YA))
        self.assertIn("kedaluwarsa", response.context["form"].errors["izin_operasional"][0])

    def test_sip_durasi_belum_dikonfirmasi_tidak_dapat_menjadi_dasar_ya(self):
        teks = "Nomor SIP : 1/SIP/2024\nNama : dr. Uji\nSIP ini berlaku 5 (lima) tahun terhitung mulai tanggal 1 Juli 2024"
        sip = self.dokumen(JenisDokumen.SIP, verifikasi=False, teks=teks)
        self.assertIn("surat_izin_praktik", legalitas.validasi_jawaban(self.jawaban(surat_izin_praktik=YA), self.kredensial, lengkap=True))

        dokumen_services.konfirmasi_dokumen(
            sip, {"nama_dokter": "dr. Uji", "nomor": "1/SIP/2024", "tanggal_berakhir": HARI_INI + timedelta(days=30)}, oleh=self.admin
        )
        self.assertEqual(legalitas.validasi_jawaban(self.jawaban(surat_izin_praktik=YA), self.kredensial, lengkap=True), {})


class DraftYaSementaraTests(LegalitasTestBase):
    """Draft YA tanpa dokumen terverifikasi: boleh disimpan, tetapi sementara dan belum lolos legalitas."""

    def test_draft_ya_sip_unverified_yang_belum_diketahui_expired_boleh_disimpan(self):
        self.dokumen(JenisDokumen.SIP, verifikasi=False)

        response = self.kirim("simpan_draft", {"surat_izin_praktik": YA}, follow=True)

        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(self.aspek().surat_izin_praktik, YA)
        self.assertEqual(pesan(response)[0], PESAN_DRAFT)

    def test_draft_ya_tanpa_dokumen_sama_sekali_boleh_disimpan_sebagai_sementara(self):
        self.kirim("simpan_draft", {"izin_operasional": YA, "surat_izin_praktik": YA})
        self.assertEqual((self.aspek().izin_operasional, self.aspek().surat_izin_praktik), (YA, YA))

    def test_ui_menandai_draft_ya_sebagai_sementara_bukan_lolos(self):
        self.dokumen(JenisDokumen.SIP, verifikasi=False)

        response = self.kirim("simpan_draft", {"surat_izin_praktik": YA, "izin_operasional": YA}, follow=True)

        peringatan = [m for m in response.context["messages"] if m.level_tag == "warning"]
        self.assertEqual(len(peringatan), 1)
        self.assertIn("SEMENTARA", peringatan[0].message)
        self.assertIn("Surat Izin Operasional dan Surat Izin Praktik (SIP)", peringatan[0].message)
        self.assertContains(response, "Jawaban Ya belum didukung dokumen", count=2)
        self.assertNotContains(response, "tidak lagi didukung dokumen")
        self.assertFalse(response.context["langkah"][1]["selesai"])  # stepper: Legalitas belum lengkap
        for b in response.context["butir"][:2]:
            self.assertTrue(b["sementara"])
        # YA tidak dinonaktifkan: belum diketahui kedaluwarsa.
        self.assertNotContains(response, 'id="id_legalitas-surat_izin_praktik_0" disabled')

        detail = self.client.get(self.url_detail)
        self.assertContains(detail, "(sementara, belum lolos legalitas)", count=2)

    def test_jawaban_ya_yang_didukung_dokumen_valid_tidak_ditandai_sementara(self):
        self.sip_berlaku()
        self.kirim("simpan_draft", {"surat_izin_praktik": YA})
        response = self.client.get(self.url)
        self.assertFalse(response.context["butir"][1]["sementara"])
        self.assertNotContains(response, "SEMENTARA")

    def test_simpan_dan_lanjutkan_menolak_draft_ya_yang_belum_punya_dokumen_valid(self):
        self.dokumen(JenisDokumen.SIP, verifikasi=False)
        self.kirim("simpan_draft", {"izin_operasional": YA, "surat_izin_praktik": YA})

        response = self.kirim("simpan_lanjut", self.jawaban(izin_operasional=YA, surat_izin_praktik=YA))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context["form"].errors), {"izin_operasional", "surat_izin_praktik"})
        # Jawaban draft lama tidak berubah dan kredensial tidak maju.
        self.assertEqual((self.aspek().izin_operasional, self.aspek().surat_izin_praktik), (YA, YA))
        self.assertFalse(legalitas.legalitas_lengkap(self.kredensial))

    def test_draft_ya_lalu_sip_diverifikasi_expired_ya_tidak_lagi_dapat_dipakai(self):
        sip = self.dokumen(JenisDokumen.SIP, verifikasi=False)
        self.kirim("simpan_draft", {"surat_izin_praktik": YA})
        dokumen_services.konfirmasi_dokumen(
            sip, {"nama_dokter": "dr. Uji", "nomor": "1/SIP", "tanggal_berakhir": HARI_INI - timedelta(days=1)}, oleh=self.admin
        )

        halaman = self.client.get(self.url)
        self.assertContains(
            halaman, 'name="legalitas-surat_izin_praktik" value="YA" form="form-legalitas" id="id_legalitas-surat_izin_praktik_0" disabled'
        )
        self.assertFalse(halaman.context["butir"][1]["sementara"])  # bukan sementara: sudah pasti tidak berlaku
        self.assertContains(halaman, "tidak lagi didukung dokumen")
        response = self.kirim("simpan_draft", {"surat_izin_praktik": YA})
        self.assertIn("surat_izin_praktik", response.context["form"].errors)

    def test_sip_campuran_expired_dan_belum_terverifikasi_tetap_boleh_draft(self):
        self.dokumen(JenisDokumen.SIP, berakhir=HARI_INI - timedelta(days=1))
        self.dokumen(JenisDokumen.SIP, verifikasi=False)  # belum diketahui: bisa masih berlaku
        self.assertFalse(legalitas.evaluasi_sip(self.kredensial).ya_dilarang)
        self.assertRedirects(self.kirim("simpan_draft", {"surat_izin_praktik": YA}), self.url)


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
