"""Halaman Aspek Lainnya lewat HTTP: tampilan, Simpan Draft/Lanjutkan, keamanan, stepper."""

import re

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.aspek_lainnya import katalog, services
from apps.aspek_lainnya.models import AspekLainnya, LogAspekLainnya
from apps.kredensial.models import Kredensial, StatusKredensial

from .base import BELUM, AspekLainnyaTestMixin, jawaban, jawaban_maks, jawaban_min

PESAN_LANJUT = "Data Aspek Lainnya berhasil disimpan. Lanjutkan ke Review."


def pesan(response):
    return [m.message for m in response.context["messages"]]


class AspekLainnyaViewTestBase(AspekLainnyaTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def muat(self, kredensial=None):
        return AspekLainnya.objects.get(kredensial=kredensial or self.kredensial)


class HalamanAspekLainnyaTests(AspekLainnyaViewTestBase):
    def test_url_halaman(self):
        self.assertEqual(self.url, f"/kredensial/{self.kredensial.pk}/aspek-lainnya/")

    def test_halaman_menampilkan_semua_butir(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aspek Lainnya")
        for b in katalog.SEMUA_BUTIR:
            with self.subTest(butir=b.kode):
                self.assertContains(response, f">{b.label}</td>", html=False)
                self.assertContains(response, f'name="lainnya-{b.kode}"', count=len(b.pilihan))
        self.assertNotContains(response, "Nilai Aspek (c)")  # nilai scoring tidak tampil pada halaman pengisian
        self.assertNotContains(response, "maks. 8")
        self.assertContains(response, 'name="aksi" value="simpan"', count=1)  # satu tombol Simpan
        self.assertNotContains(response, "Simpan Draft")
        self.assertNotContains(response, "butir belum dijawab")  # keterangan pelengkap dihapus
        self.assertNotRegex(response.content.decode(), r"checked")  # belum dijawab = tidak ada pilihan terpilih

    def test_urutan_butir_sesuai_formulir(self):
        html = self.client.get(self.url).content.decode()
        posisi = [html.index(f'name="lainnya-{kode}"') for kode in katalog.ITEM]
        self.assertEqual(posisi, sorted(posisi))
        posisi_label = [html.index(label) for label in (
            "Standar pelayanan",
            "Prosedur administrasi dan pelaporan",
            "Kesediaan menggunakan aplikasi PLKK",
            "Kesediaan memasang logo PLKK dan media informasi",
        )]  # fmt: skip
        self.assertEqual(posisi_label, sorted(posisi_label))

    def test_pilihan_sesuai_formulir_tanpa_angka_nilai(self):
        """Radio, kode, dan label Ya/Tidak tetap; angka nilai scoring TIDAK tampil di samping pilihan."""
        html = self.client.get(self.url).content.decode()
        for b in katalog.SEMUA_BUTIR:
            with self.subTest(butir=b.kode):
                nilai_radio = re.findall(rf'name="lainnya-{b.kode}" value="([^"]+)"', html)
                self.assertEqual(nilai_radio, ["TIDAK", "YA"])  # tanpa BELUM_DIJAWAB
                for label, kode in (("Tidak", "TIDAK"), ("Ya", "YA")):
                    pola = rf'value="{kode}"[^>]*id="id_lainnya-{b.kode}_\d+"[^>]*> <span>{label}</span></label>'
                    self.assertRegex(html, pola)
        self.assertNotIn("nilai-pilihan", html)

    def test_nilai_internal_katalog_tidak_berubah(self):
        """Angka disembunyikan hanya dari UI: Tidak = 0 dan Ya = 2 tetap di katalog (maks. 4 x 2 = 8)."""
        self.assertEqual(katalog.NILAI_MAKS, 8)
        for b in katalog.SEMUA_BUTIR:
            self.assertEqual([(p.kode, p.nilai) for p in b.pilihan], [("TIDAK", 0), ("YA", 2)])

    def test_stepper_aspek_lainnya_aktif_review_tersedia(self):
        # Tahap 7: Review tersedia (sebelumnya "Belum tersedia").
        response = self.client.get(self.url)
        langkah = response.context["langkah"]
        self.assertEqual(
            [l["label"] for l in langkah], ["Identitas", "Legalitas", "SDM", "Sarana & Prasarana", "Aspek Lainnya", "Review"]
        )
        self.assertEqual([l["aktif"] for l in langkah], [False, False, False, False, True, False])
        self.assertEqual([l["tersedia"] for l in langkah], [True] * 6)
        self.assertEqual(langkah[5]["keterangan"], "Belum siap dinilai")
        self.assertContains(response, 'aria-current="step"', count=1)
        self.assertNotContains(response, 'aria-disabled="true"')
        self.assertNotContains(response, "Belum tersedia")
        for url_name in ("kredensial:identitas", "kredensial:legalitas", "sdm:sdm", "sarpras:sarpras", "kredensial:review"):
            self.assertContains(response, f'href="{reverse(url_name, args=[self.kredensial.pk])}"')

    def test_halaman_aspek_lainnya_dan_detail_tidak_menghitung_scoring_keseluruhan(self):
        # Scoring keseluruhan hanya di halaman Review (Tahap 7), bukan di halaman Aspek Lainnya/ringkasan.
        self.assertEqual(self.client.get(f"{self.url_detail}lainnya/").status_code, 404)
        self.kirim("simpan_lanjut", jawaban_maks())
        for url in (self.url, self.url_detail):
            response = self.client.get(url)
            for teks in ("/319", "/ 319", "Nilai Kredensial", "Total Nilai Akhir", "Kategori A", "&times; 2", "Nilai Akhir"):
                self.assertNotContains(response, teks)


class SimpanDraftTests(AspekLainnyaViewTestBase):
    def test_draft_kosong_boleh(self):
        response = self.kirim("simpan_draft", follow=True)
        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(pesan(response), ["Draft Aspek Lainnya berhasil disimpan."])
        self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
        self.assertIsNone(self.muat().nilai_aspek_c)

    def test_draft_sebagian_boleh_dan_subtotal_sementara_bukan_final(self):
        response = self.kirim("simpan_draft", jawaban(standar_pelayanan="YA", kesediaan_aplikasi_plkk="TIDAK"), follow=True)
        aspek = self.muat()
        self.assertEqual((aspek.standar_pelayanan, aspek.kesediaan_aplikasi_plkk), ("YA", "TIDAK"))
        self.assertEqual(aspek.belum_dijawab(), ["prosedur_administrasi_pelaporan", "kesediaan_logo_media_informasi"])
        self.assertIsNone(aspek.nilai_aspek_c)
        hasil = response.context["hasil_nilai"]
        self.assertFalse(hasil.final)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertEqual(hasil.subtotal_sementara, 2)
        self.assertNotContains(response, "subtotal sementara")  # subtotal tidak tampil di halaman pengisian
        self.assertNotContains(response, "(sementara)")
        self.assertEqual(response.context["jumlah_belum_dijawab"], 2)  # hitungan tetap, teksnya tidak ditampilkan
        self.assertFalse(response.context["langkah"][4]["selesai"])
        self.assertRegex(response.content.decode(), r'name="lainnya-standar_pelayanan" value="YA"[^>]*checked')
        self.assertRegex(response.content.decode(), r'name="lainnya-kesediaan_aplikasi_plkk" value="TIDAK"[^>]*checked')

    def test_draft_seluruh_dijawab_boleh_tanpa_mencatat_nilai_final(self):
        response = self.kirim("simpan_draft", jawaban_maks(), follow=True)
        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(self.muat().jawaban(), jawaban_maks())
        self.assertIsNone(self.muat().nilai_aspek_c)  # hanya Simpan & Lanjutkan yang mencatat nilai c

    def test_belum_dijawab_bukan_tidak_dan_bukan_nilai_0(self):
        self.kirim("simpan_draft", jawaban_min(standar_pelayanan=BELUM))
        response = self.client.get(self.url)
        hasil = response.context["hasil_nilai"]
        self.assertIsNone(hasil.nilai_aspek)
        self.assertEqual(self.muat().standar_pelayanan, BELUM)
        self.assertNotContains(response, "subtotal sementara")
        self.assertEqual(response.context["jumlah_belum_dijawab"], 1)  # hitungan tetap, teksnya tidak ditampilkan
        self.assertFalse(response.context["langkah"][4]["selesai"])

    def test_aksi_tidak_dikenal_dianggap_draft(self):
        self.kirim("hapus_semua", jawaban_maks())
        self.assertEqual(self.muat().standar_pelayanan, "YA")
        self.assertIsNone(self.muat().nilai_aspek_c)

    def test_draft_ditolak_bila_pilihan_tidak_valid(self):
        response = self.kirim("simpan_draft", jawaban(standar_pelayanan="MILIK", kesediaan_aplikasi_plkk="YA"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pilihan tidak valid.")
        self.assertEqual(pesan(response), ["Draft Aspek Lainnya belum disimpan. Periksa pesan yang bertanda salah."])
        self.assertEqual(self.muat().kesediaan_aplikasi_plkk, BELUM)  # tidak ada yang tersimpan sebagian


class SimpanLanjutkanTests(AspekLainnyaViewTestBase):
    def test_lanjut_gagal_bila_belum_lengkap(self):
        response = self.kirim("simpan_lanjut", jawaban_maks(standar_pelayanan=BELUM))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            pesan(response), ["Data Aspek Lainnya belum disimpan. Jawab semua butir dan periksa pesan yang bertanda salah."]
        )
        self.assertEqual(response.context["form"].errors, {"standar_pelayanan": ["Pilih salah satu jawaban."]})
        aspek = self.muat()
        self.assertEqual(aspek.prosedur_administrasi_pelaporan, BELUM)  # tidak ada yang tersimpan
        self.assertIsNone(aspek.nilai_aspek_c)
        self.assertFalse(LogAspekLainnya.objects.exists())

    def test_lanjut_kosong_gagal(self):
        response = self.kirim("simpan_lanjut")
        self.assertEqual(len(response.context["form"].errors), 4)

    def test_lanjut_berhasil_menghitung_c_status_tetap_dan_menuju_review(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        response = self.kirim("simpan_lanjut", jawaban_maks(), follow=True)

        self.assertEqual(response.redirect_chain, [(reverse("kredensial:review", args=[self.kredensial.pk]), 302)])
        self.assertEqual(pesan(response), [PESAN_LANJUT])
        aspek = self.muat()
        self.assertEqual(aspek.nilai_aspek_c, 8)
        self.assertEqual(aspek.dinilai_oleh, self.admin)
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        langkah = response.context["langkah"]
        self.assertTrue(langkah[4]["selesai"])
        self.assertEqual(langkah[4]["keterangan"], "Lengkap")
        self.assertTrue(langkah[5]["aktif"])
        self.assertEqual(langkah[5]["keterangan"], "Belum siap dinilai")  # bagian lain belum lengkap
        self.assertContains(response, "Edit Aspek Lainnya")
        self.assertContains(response, '<span class="nilai-aspek__angka">8</span> / 8', html=False)

    def test_lanjut_minimum_menghasilkan_0_dan_tetap_lengkap(self):
        self.kirim("simpan_lanjut", jawaban_min())
        self.assertEqual(self.muat().nilai_aspek_c, 0)
        self.assertTrue(services.aspek_lainnya_lengkap(self.kredensial))

    def test_lanjut_kombinasi_dihitung_benar(self):
        self.kirim("simpan_lanjut", jawaban_min(prosedur_administrasi_pelaporan="YA", kesediaan_logo_media_informasi="YA"))
        self.assertEqual(self.muat().nilai_aspek_c, 2 + 2)

    def test_status_draft_tidak_berubah(self):
        self.assertEqual(self.kredensial.status, StatusKredensial.DRAFT)
        self.kirim("simpan_lanjut", jawaban_maks())
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.DRAFT)

    def test_nilai_c_dan_subtotal_palsu_dari_browser_tidak_dipercaya(self):
        data = {f"lainnya-{k}": v for k, v in jawaban_min(standar_pelayanan="YA").items()}
        data.update(
            {
                "aksi": "simpan_lanjut",
                "lainnya-nilai_aspek_c": "8",
                "nilai_aspek_c": "8",
                "c": "8",
                "subtotal": "8",
                "lainnya-subtotal": "8",
                "lainnya-rincian_nilai": '{"nilai_aspek": 8}',
                "nilai": "99",
            }
        )
        self.client.post(self.url, data)
        aspek = self.muat()
        self.assertEqual(aspek.nilai_aspek_c, 2)  # dihitung ulang server dari jawaban
        self.assertEqual(aspek.rincian_nilai["nilai_aspek"], 2)

    def test_manipulasi_pilihan_ditolak(self):
        dasar = {f"lainnya-{k}": v for k, v in jawaban_maks().items()}
        for aksi in ("simpan_lanjut", "simpan_draft"):
            for salah in ("2", "0", "BELUM_DIJAWAB", "ya", "YA ", "MILIK", "ADA", "<script>"):
                with self.subTest(aksi=aksi, jawaban=salah):
                    response = self.client.post(self.url, {**dasar, "aksi": aksi, "lainnya-standar_pelayanan": salah})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["form"].errors, {"standar_pelayanan": ["Pilihan tidak valid."]})
        self.assertIsNone(self.muat().nilai_aspek_c)
        self.assertEqual(set(self.muat().jawaban().values()), {BELUM})

    def test_post_ganda_satu_butir_ditolak(self):
        dasar = {f"lainnya-{k}": v for k, v in jawaban_min().items()}
        for aksi in ("simpan_draft", "simpan_lanjut"):
            for nilai in (["TIDAK", "YA"], ["YA", "TIDAK"], ["YA", "YA"]):
                with self.subTest(aksi=aksi, nilai=nilai):
                    response = self.client.post(self.url, {**dasar, "aksi": aksi, "lainnya-kesediaan_aplikasi_plkk": nilai})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["form"].errors, {"kesediaan_aplikasi_plkk": ["Pilihan tidak valid."]})
        self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
        self.assertFalse(LogAspekLainnya.objects.exists())

    def test_field_suntikan_diabaikan(self):
        data = {f"lainnya-{k}": v for k, v in jawaban_min().items()}
        data.update({"aksi": "simpan_lanjut", "lainnya-butir_5": "YA", "lainnya-bonus": "YA", "lainnya-genset": "YA", "sarpras-genset": "YA"})
        self.client.post(self.url, data)
        aspek = self.muat()
        self.assertEqual(aspek.nilai_aspek_c, 0)
        self.assertEqual([b["kode"] for b in aspek.rincian_nilai["butir"]], list(katalog.ITEM))
        self.assertEqual(aspek.kredensial.aspek_sarpras.genset, BELUM)  # tidak menyentuh Sarpras

    def test_riwayat_penyimpanan_tampil(self):
        self.kirim("simpan_draft", jawaban(standar_pelayanan="YA"))
        response = self.client.get(self.url)
        self.assertContains(response, "Riwayat penyimpanan")
        self.assertEqual(LogAspekLainnya.objects.filter(kredensial=self.kredensial).count(), 1)


class KeamananAspekLainnyaTests(AspekLainnyaViewTestBase):
    def setUp(self):
        super().setUp()
        self.lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        self.url_lain = reverse("aspek_lainnya:aspek_lainnya", args=[self.lain.pk])

    def test_tanpa_login_halaman_dan_simpan_bisa(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.kirim("simpan_lanjut", jawaban_maks())
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("login", response.url)
        aspek = self.muat()
        self.assertNotEqual(aspek.standar_pelayanan, BELUM)
        self.assertEqual(aspek.diperbarui_oleh, get_system_actor())

    def test_kredensial_tidak_ada_404(self):
        url = reverse("aspek_lainnya:aspek_lainnya", args=[99999])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.kirim("simpan_lanjut", jawaban_maks(), url=url).status_code, 404)
        self.assertFalse(AspekLainnya.objects.filter(kredensial_id=99999).exists())

    def test_url_adalah_authority_kredensial_id_tersembunyi_diabaikan(self):
        data = {f"lainnya-{k}": v for k, v in jawaban_maks().items()}
        for kunci in ("kredensial", "kredensial_id", "lainnya-kredensial", "lainnya-kredensial_id", "pk"):
            data[kunci] = str(self.lain.pk)
        self.client.post(self.url, {"aksi": "simpan_lanjut", **data})

        self.assertEqual(self.muat().nilai_aspek_c, 8)
        lain = self.muat(self.lain)
        self.assertEqual(set(lain.jawaban().values()), {BELUM})
        self.assertIsNone(lain.nilai_aspek_c)
        self.assertFalse(LogAspekLainnya.objects.filter(kredensial=self.lain).exists())

    def test_jawaban_kredensial_lain_tidak_tampil_dan_tidak_berubah(self):
        services.simpan_aspek_lainnya(self.lain, jawaban_maks(), oleh=self.admin, lengkap=True)
        response = self.client.get(self.url)
        self.assertEqual(response.context["aspek"].kredensial_id, self.kredensial.pk)
        self.assertNotRegex(response.content.decode(), r"checked")
        self.kirim("simpan_draft", jawaban(standar_pelayanan="TIDAK"))
        self.assertEqual(self.muat(self.lain).standar_pelayanan, "YA")
        self.assertEqual(self.muat(self.lain).nilai_aspek_c, 8)

    def test_kredensial_terkunci_dialihkan_ke_detail(self):
        for status in (StatusKredensial.READY_FOR_EXPORT,):  # WAITING/COMPLETED tetap dapat diedit (revisi + export ulang)
            with self.subTest(status=status):
                Kredensial.objects.filter(pk=self.kredensial.pk).update(status=status)
                for response in (self.client.get(self.url), self.kirim("simpan_lanjut", jawaban_maks()), self.kirim("simpan_draft", jawaban_maks())):
                    self.assertRedirects(response, self.url_detail)
                self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
                detail = self.client.get(self.url_detail)
                self.assertNotContains(detail, "Isi Aspek Lainnya")
        self.assertFalse(LogAspekLainnya.objects.exists())

    def test_get_tidak_mengubah_data(self):
        self.client.get(self.url + "?lainnya-standar_pelayanan=YA&aksi=simpan_lanjut")
        self.assertEqual(self.muat().standar_pelayanan, BELUM)
        self.assertFalse(LogAspekLainnya.objects.exists())

    @override_settings(ROOT_URLCONF="apps.core.tests.urls_admin")
    def test_admin_django_hanya_baca(self):
        root = get_user_model().objects.create_superuser("root", password="x")
        self.client.force_login(root)
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        aspek = self.muat()
        for model in ("aspeklainnya", "logaspeklainnya"):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:aspek_lainnya_{model}_add")).status_code, 403)
                self.assertEqual(self.client.get(reverse(f"admin:aspek_lainnya_{model}_changelist")).status_code, 200)
        url = reverse("admin:aspek_lainnya_aspeklainnya_change", args=[aspek.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"standar_pelayanan": "TIDAK", "nilai_aspek_c": "0"})
        self.assertEqual((self.muat().standar_pelayanan, self.muat().nilai_aspek_c), ("YA", 8))
        hapus = reverse("admin:aspek_lainnya_aspeklainnya_delete", args=[aspek.pk])
        self.assertEqual(self.client.post(hapus, {"post": "yes"}).status_code, 403)


class DetailKredensialTests(AspekLainnyaViewTestBase):
    def test_detail_menampilkan_ringkasan_tanpa_menulis_db(self):
        AspekLainnya.objects.filter(kredensial=self.kredensial).delete()  # kredensial tanpa baris
        response = self.client.get(self.url_detail)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h2>Aspek Lainnya</h2>", html=False)
        self.assertContains(response, "Isi Aspek Lainnya")
        self.assertContains(response, "Belum lengkap (4 butir belum dijawab)")
        self.assertFalse(AspekLainnya.objects.filter(kredensial=self.kredensial).exists())
        # Halaman Aspek Lainnya membuat baris kosong bila belum ada.
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(set(self.muat().jawaban().values()), {BELUM})

    def test_draft_setelah_lanjut_membuat_tahap_tidak_lengkap_lagi(self):
        self.kirim("simpan_lanjut", jawaban_maks())
        self.kirim("simpan_draft", jawaban_maks(standar_pelayanan=BELUM))
        self.assertIsNone(self.muat().nilai_aspek_c)
        response = self.client.get(self.url_detail)
        self.assertFalse(response.context["langkah"][4]["selesai"])
        self.assertContains(response, "Belum lengkap (1 butir belum dijawab)")
