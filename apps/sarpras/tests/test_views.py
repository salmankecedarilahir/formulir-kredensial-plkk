"""Halaman Aspek Sarana dan Prasarana lewat HTTP: tampilan, Simpan Draft/Lanjutkan, keamanan, stepper."""

import re

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.sarpras import katalog, services
from apps.sarpras.models import AspekSarpras, LogSarpras

from .base import BELUM, SarprasTestMixin, jawaban, jawaban_maks, jawaban_min

PESAN_LANJUT = "Data Sarana dan Prasarana berhasil disimpan. Lanjutkan pengisian Aspek Lainnya."


def pesan(response):
    return [m.message for m in response.context["messages"]]


class SarprasViewTestBase(SarprasTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def muat(self, kredensial=None):
        return AspekSarpras.objects.get(kredensial=kredensial or self.kredensial)


class HalamanSarprasTests(SarprasViewTestBase):
    def test_halaman_menampilkan_semua_kelompok_dan_butir(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aspek Sarana dan Prasarana")
        for k in katalog.KELOMPOK:
            self.assertContains(response, f'id="kelompok-{k.kode}"')
            self.assertContains(response, f"<h2>{k.label}</h2>", html=False)
        for b in katalog.SEMUA_BUTIR:
            with self.subTest(butir=b.kode):
                self.assertContains(response, f">{b.label}</td>", html=False)
                self.assertContains(response, f'name="sarpras-{b.kode}"', count=len(b.pilihan))
        self.assertNotContains(response, "Nilai Aspek (b)")  # nilai scoring tidak tampil pada halaman pengisian
        self.assertNotContains(response, "maks. 57")
        self.assertContains(response, 'name="aksi" value="simpan"', count=1)  # satu tombol Simpan
        self.assertNotContains(response, "Simpan Draft")

    def test_urutan_butir_sesuai_katalog_formulir(self):
        html = self.client.get(self.url).content.decode()
        posisi = [html.index(f'name="sarpras-{kode}"') for kode in katalog.ITEM]
        self.assertEqual(posisi, sorted(posisi))
        posisi_kelompok = [html.index(f'id="kelompok-{k.kode}"') for k in katalog.KELOMPOK]
        self.assertEqual(posisi_kelompok, sorted(posisi_kelompok))

    def test_pilihan_sesuai_formulir_tanpa_angka_nilai(self):
        """Radio, kode, dan label tetap; angka nilai scoring TIDAK tampil di samping pilihan (nilai tetap di katalog)."""
        html = self.client.get(self.url).content.decode()
        for b in katalog.SEMUA_BUTIR:
            with self.subTest(butir=b.kode):
                nilai_radio = re.findall(rf'name="sarpras-{b.kode}" value="([^"]+)"', html)
                self.assertEqual(nilai_radio, list(b.kode_pilihan))  # urutan pilihan formulir, tanpa BELUM_DIJAWAB
                for p in b.pilihan:
                    # label langsung diikuti penutup <label>: tidak ada elemen angka di samping pilihan
                    pola = rf'value="{p.kode}"[^>]*id="id_sarpras-{b.kode}_\d+"[^>]*> <span>{re.escape(p.label)}</span></label>'
                    self.assertRegex(html, pola)
        self.assertNotIn("nilai-pilihan", html)

    def test_nilai_internal_katalog_tidak_berubah(self):
        """Angka disembunyikan hanya dari UI: nilai pilihan di katalog tetap (maks. 57 = jumlah nilai tertinggi)."""
        self.assertEqual(katalog.NILAI_MAKS, 57)
        self.assertEqual(sum(b.nilai_maks for b in katalog.SEMUA_BUTIR), 57)
        self.assertEqual(katalog.BUTIR["genset"].ambil_pilihan("YA").nilai, 2)
        self.assertEqual(katalog.BUTIR["genset"].ambil_pilihan("TIDAK").nilai, 0)
        self.assertEqual([p.nilai for p in katalog.BUTIR["tempat_parkir"].pilihan], [0, 1, 1, 2])

    def test_label_ui_memakai_ejaan_benar_untuk_salah_ketik_formulir(self):
        response = self.client.get(self.url)
        for benar, salah in (
            ("Dilewati kendaraan umum", "kendaran umum"),
            ("Ruang administrasi dan manajemen", "adminitrasi"),
            ("Sistem kepuasan pelayanan", "kepuasaan"),
        ):
            self.assertContains(response, benar)
            self.assertNotContains(response, salah)

    def test_stepper_sarpras_aktif_aspek_lainnya_dan_review_tersedia(self):
        response = self.client.get(self.url)
        langkah = response.context["langkah"]
        self.assertEqual(
            [l["label"] for l in langkah], ["Identitas", "Legalitas", "SDM", "Sarana & Prasarana", "Aspek Lainnya", "Review"]
        )
        self.assertEqual([l["aktif"] for l in langkah], [False, False, False, True, False, False])
        self.assertEqual([l["tersedia"] for l in langkah], [True] * 6)  # Tahap 7: Review tersedia
        self.assertEqual([l["keterangan"] for l in langkah][4:], ["Belum lengkap", "Belum siap dinilai"])
        self.assertContains(response, 'aria-current="step"', count=1)
        self.assertNotContains(response, 'aria-disabled="true"')
        for url_name in ("kredensial:identitas", "kredensial:legalitas", "sdm:sdm", "aspek_lainnya:aspek_lainnya", "kredensial:review"):
            self.assertContains(response, f'href="{reverse(url_name, args=[self.kredensial.pk])}"')

    def test_tidak_ada_halaman_dummy(self):
        self.assertEqual(self.client.get(f"{self.url_detail}lainnya/").status_code, 404)


class SimpanDraftTests(SarprasViewTestBase):
    def test_draft_kosong_boleh(self):
        response = self.kirim("simpan_draft", follow=True)
        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(pesan(response), ["Draft Sarana dan Prasarana berhasil disimpan."])
        self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
        self.assertIsNone(self.muat().nilai_aspek_b)

    def test_draft_sebagian_boleh_dan_subtotal_sementara_tidak_final(self):
        response = self.kirim("simpan_draft", jawaban(genset="YA", ambulans="YA", tempat_parkir="RODA_DUA"), follow=True)
        aspek = self.muat()
        self.assertEqual((aspek.genset, aspek.ambulans, aspek.tempat_parkir), ("YA", "YA", "RODA_DUA"))
        self.assertEqual(len(aspek.belum_dijawab()), 39)
        self.assertIsNone(aspek.nilai_aspek_b)  # draft tidak memaksakan nilai
        hasil = response.context["hasil_nilai"]
        self.assertFalse(hasil.final)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertEqual(hasil.subtotal_sementara, 5)
        self.assertNotContains(response, "subtotal sementara")  # subtotal tidak tampil di halaman pengisian
        self.assertNotContains(response, "Subtotal")
        self.assertEqual(response.context["jumlah_belum_dijawab"], 39)  # hitungan tetap, teksnya tidak ditampilkan
        self.assertFalse(response.context["langkah"][3]["selesai"])
        # pilihan tersimpan tampil terpilih
        self.assertRegex(response.content.decode(), r'name="sarpras-genset" value="YA"[^>]*checked')

    def test_aksi_tidak_dikenal_dianggap_draft(self):
        self.kirim("hapus_semua", jawaban(genset="YA"))
        self.assertEqual(self.muat().genset, "YA")
        self.assertIsNone(self.muat().nilai_aspek_b)

    def test_draft_ditolak_bila_pilihan_tidak_valid(self):
        response = self.kirim("simpan_draft", jawaban(genset="MILIK", ambulans="YA"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pilihan tidak valid.")
        self.assertEqual(pesan(response), ["Draft Sarana dan Prasarana belum disimpan. Periksa pesan yang bertanda salah."])
        self.assertEqual(self.muat().ambulans, BELUM)  # tidak ada yang tersimpan sebagian


    def test_tempat_parkir_post_ganda_ditolak_draft_dan_lanjut(self):
        dasar = {f"sarpras-{k}": v for k, v in jawaban_min().items()}
        for aksi in ("simpan_draft", "simpan_lanjut"):
            for nilai in (["RODA_DUA", "RODA_EMPAT"], ["RODA_DUA_DAN_EMPAT", "TIDAK_ADA"], ["RODA_DUA", "RODA_DUA"]):
                with self.subTest(aksi=aksi, nilai=nilai):
                    response = self.client.post(self.url, {
                        **dasar, "aksi": aksi, "sarpras-tempat_parkir": nilai,
                    })
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["form"].errors, {"tempat_parkir": ["Pilihan tidak valid."]})
                    self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
                    self.assertIsNone(self.muat().nilai_aspek_b)
                    self.assertFalse(LogSarpras.objects.filter(kredensial=self.kredensial).exists())

    def test_tempat_parkir_nilai_buatan_ditolak_draft_dan_lanjut(self):
        dasar = {f"sarpras-{k}": v for k, v in jawaban_min().items()}
        for aksi in ("simpan_draft", "simpan_lanjut"):
            for nilai in ("3", "RODA_DUA+RODA_EMPAT", "TIDAK_DIKENAL"):
                with self.subTest(aksi=aksi, nilai=nilai):
                    response = self.client.post(self.url, {
                        **dasar, "aksi": aksi, "sarpras-tempat_parkir": nilai,
                    })
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["form"].errors, {"tempat_parkir": ["Pilihan tidak valid."]})
                    self.assertEqual(self.muat().tempat_parkir, BELUM)
                    self.assertIsNone(self.muat().nilai_aspek_b)


class SimpanLanjutkanTests(SarprasViewTestBase):
    def test_lanjut_gagal_bila_belum_lengkap(self):
        response = self.kirim("simpan_lanjut", jawaban_maks(genset=BELUM, apar=BELUM))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            pesan(response), ["Data Sarana dan Prasarana belum disimpan. Jawab semua butir dan periksa pesan yang bertanda salah."]
        )
        self.assertEqual(response.context["form"].errors, {"genset": ["Pilih salah satu jawaban."], "apar": ["Pilih salah satu jawaban."]})
        aspek = self.muat()
        self.assertEqual(aspek.kepemilikan, BELUM)  # tidak ada yang tersimpan
        self.assertIsNone(aspek.nilai_aspek_b)

    def test_lanjut_kosong_gagal(self):
        response = self.kirim("simpan_lanjut")
        self.assertEqual(len(response.context["form"].errors), 42)

    def test_lanjut_berhasil_menghitung_b_status_tetap_dan_menuju_aspek_lainnya(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        response = self.kirim("simpan_lanjut", jawaban_maks(), follow=True)

        # Tahap 6: Simpan & Lanjutkan Sarpras kini menuju halaman Aspek Lainnya.
        self.assertEqual(response.redirect_chain, [(reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk]), 302)])
        self.assertEqual(pesan(response), [PESAN_LANJUT])
        aspek = self.muat()
        self.assertEqual(aspek.nilai_aspek_b, 57)
        self.assertEqual(aspek.dinilai_oleh, self.admin)
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        langkah = response.context["langkah"]
        self.assertTrue(langkah[3]["selesai"])
        self.assertEqual(langkah[3]["keterangan"], "Lengkap")
        self.assertEqual([l["aktif"] for l in langkah], [False, False, False, False, True, False])
        detail = self.client.get(self.url_detail)
        self.assertContains(detail, "Aspek Sarana dan Prasarana")
        self.assertContains(detail, "Ubah Sarana &amp; Prasarana")
        self.assertContains(detail, "57 <span class=\"muted\">/ maks. 57</span>", html=False)
        # Tidak ada scoring keseluruhan pada tahap ini.
        for teks in ("319", "Nilai Kredensial", "Total Nilai Akhir", "Kategori A"):
            self.assertNotContains(response, teks)

    def test_lanjut_minimum_menghasilkan_0_dan_tetap_lengkap(self):
        self.kirim("simpan_lanjut", jawaban_min())
        self.assertEqual(self.muat().nilai_aspek_b, 0)
        self.assertTrue(services.sarpras_lengkap(self.kredensial))

    def test_lanjut_kombinasi_dihitung_benar(self):
        data = jawaban_min(kepemilikan="MILIK", tempat_parkir="RODA_DUA_DAN_EMPAT", ruang_operasi="YA", televisi="YA", homecare="YA")
        self.kirim("simpan_lanjut", data)
        self.assertEqual(self.muat().nilai_aspek_b, 1 + 2 + 2 + 1 + 2)

    def test_status_draft_tidak_berubah_oleh_sarpras(self):
        self.assertEqual(self.kredensial.status, StatusKredensial.DRAFT)
        self.kirim("simpan_lanjut", jawaban_maks())
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.DRAFT)

    def test_nilai_skor_palsu_dari_browser_tidak_dipercaya(self):
        data = {f"sarpras-{k}": v for k, v in jawaban_min(genset="YA").items()}
        data.update(
            {
                "aksi": "simpan_lanjut",
                "sarpras-nilai_aspek_b": "57",
                "nilai_aspek_b": "57",
                "subtotal": "57",
                "sarpras-rincian_nilai": '{"nilai_aspek": 57}',
                "nilai": "99",
            }
        )
        self.client.post(self.url, data)
        aspek = self.muat()
        self.assertEqual(aspek.nilai_aspek_b, 2)  # dihitung ulang server dari jawaban
        self.assertEqual(aspek.rincian_nilai["nilai_aspek"], 2)

    def test_manipulasi_pilihan_ditolak(self):
        dasar = {f"sarpras-{k}": v for k, v in jawaban_maks().items()}
        for aksi in ("simpan_lanjut", "simpan_draft"):
            for salah in ("MILIK", "2", "BELUM_DIJAWAB", "ya", "YA ", "RODA_DUA", "<script>"):
                with self.subTest(aksi=aksi, jawaban=salah):
                    response = self.client.post(self.url, {**dasar, "aksi": aksi, "sarpras-genset": salah})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["form"].errors, {"genset": ["Pilihan tidak valid."]})
        self.assertIsNone(self.muat().nilai_aspek_b)
        self.assertEqual(self.muat().genset, BELUM)

    def test_draft_setelah_lanjut_membuat_tahap_tidak_lengkap_lagi(self):
        self.kirim("simpan_lanjut", jawaban_maks())
        self.kirim("simpan_draft", jawaban_maks(genset=BELUM))
        self.assertIsNone(self.muat().nilai_aspek_b)
        response = self.client.get(self.url_detail)
        self.assertFalse(response.context["langkah"][3]["selesai"])
        self.assertContains(response, "Belum lengkap (1 butir belum dijawab)")

    def test_riwayat_penyimpanan_tampil(self):
        self.kirim("simpan_draft", jawaban(genset="YA"))
        response = self.client.get(self.url)
        self.assertContains(response, "Riwayat penyimpanan")
        self.assertEqual(LogSarpras.objects.filter(kredensial=self.kredensial).count(), 1)


class KeamananSarprasTests(SarprasViewTestBase):
    def setUp(self):
        super().setUp()
        self.lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        self.url_lain = reverse("sarpras:sarpras", args=[self.lain.pk])

    def test_tanpa_login_halaman_dan_simpan_bisa(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.kirim("simpan_lanjut", jawaban_maks())
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("login", response.url)
        aspek = self.muat()
        self.assertNotEqual(aspek.genset, BELUM)
        self.assertEqual(aspek.diperbarui_oleh, get_system_actor())

    def test_kredensial_tidak_ada_404(self):
        url = reverse("sarpras:sarpras", args=[99999])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.kirim("simpan_lanjut", jawaban_maks(), url=url).status_code, 404)
        self.assertFalse(AspekSarpras.objects.filter(kredensial_id=99999).exists())

    def test_url_adalah_authority_kredensial_id_tersembunyi_diabaikan(self):
        data = {f"sarpras-{k}": v for k, v in jawaban_maks().items()}
        for kunci in ("kredensial", "kredensial_id", "sarpras-kredensial", "sarpras-kredensial_id", "pk"):
            data[kunci] = str(self.lain.pk)
        self.client.post(self.url, {"aksi": "simpan_lanjut", **data})

        self.assertEqual(self.muat().nilai_aspek_b, 57)
        lain = self.muat(self.lain)
        self.assertEqual(set(lain.jawaban().values()), {BELUM})
        self.assertIsNone(lain.nilai_aspek_b)
        self.assertFalse(LogSarpras.objects.filter(kredensial=self.lain).exists())

    def test_jawaban_kredensial_lain_tidak_tampil_dan_tidak_berubah(self):
        services.simpan_aspek_sarpras(self.lain, jawaban_maks(), oleh=self.admin, lengkap=True)
        response = self.client.get(self.url)
        self.assertEqual(response.context["aspek"].kredensial_id, self.kredensial.pk)
        self.assertNotRegex(response.content.decode(), r"checked")
        self.kirim("simpan_draft", jawaban(genset="TIDAK"))
        self.assertEqual(self.muat(self.lain).genset, "YA")
        self.assertEqual(self.muat(self.lain).nilai_aspek_b, 57)

    def test_kredensial_terkunci_dialihkan_ke_detail(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        for response in (self.client.get(self.url), self.kirim("simpan_lanjut", jawaban_maks())):
            self.assertRedirects(response, self.url_detail)
        self.assertEqual(self.muat().genset, BELUM)
        detail = self.client.get(self.url_detail)
        self.assertNotContains(detail, "Isi Sarana &amp; Prasarana")

    def test_get_tidak_mengubah_data(self):
        self.client.get(self.url + "?sarpras-genset=YA&aksi=simpan_lanjut")
        self.assertEqual(self.muat().genset, BELUM)
        self.assertFalse(LogSarpras.objects.exists())

    @override_settings(ROOT_URLCONF="apps.core.tests.urls_admin")
    def test_admin_django_hanya_baca(self):
        root = get_user_model().objects.create_superuser("root", password="x")
        self.client.force_login(root)
        services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        aspek = self.muat()
        for model in ("aspeksarpras", "logsarpras"):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:sarpras_{model}_add")).status_code, 403)
                self.assertEqual(self.client.get(reverse(f"admin:sarpras_{model}_changelist")).status_code, 200)
        url = reverse("admin:sarpras_aspeksarpras_change", args=[aspek.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"genset": "TIDAK", "nilai_aspek_b": "0"})
        self.assertEqual((self.muat().genset, self.muat().nilai_aspek_b), ("YA", 57))
        hapus = reverse("admin:sarpras_aspeksarpras_delete", args=[aspek.pk])
        self.assertEqual(self.client.post(hapus, {"post": "yes"}).status_code, 403)


class DetailKredensialTests(SarprasViewTestBase):
    def test_detail_menampilkan_ringkasan_sarpras_tanpa_menulis_db(self):
        AspekSarpras.objects.filter(kredensial=self.kredensial).delete()  # kredensial tanpa baris
        response = self.client.get(self.url_detail)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Aspek Sarana dan Prasarana")
        self.assertContains(response, "Isi Sarana &amp; Prasarana")
        self.assertContains(response, "Belum lengkap (42 butir belum dijawab)")
        self.assertFalse(AspekSarpras.objects.filter(kredensial=self.kredensial).exists())
        # Halaman Sarpras membuat baris kosong bila belum ada.
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
