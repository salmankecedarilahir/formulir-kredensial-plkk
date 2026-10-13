from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.kredensial.models import IdentitasPemilik, IdentitasPLKK, Kredensial, StatusKredensial

from .base import IDENTITAS_LENGKAP, DataUjiMixin

PESAN_DRAFT = "Draft identitas berhasil disimpan."
PESAN_LANJUT = "Identitas berhasil disimpan. Lanjutkan pengisian Aspek Legalitas."


def pesan(response):
    return [m.message for m in response.context["messages"]]


class IdentitasViewTestBase(DataUjiMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.admin)
        self.kredensial = self.buat_kredensial()
        self.url = reverse("kredensial:identitas", args=[self.kredensial.pk])
        self.url_detail = reverse("kredensial:detail", args=[self.kredensial.pk])
        self.url_legalitas = reverse("kredensial:legalitas", args=[self.kredensial.pk])

    def kirim(self, aksi, data=None, **kwargs):
        payload = dict(data or {})
        if aksi is not None:
            payload["aksi"] = aksi
        return self.client.post(self.url, payload, **kwargs)

    def muat(self, kredensial=None):
        kredensial = kredensial or self.kredensial
        return (
            Kredensial.objects.get(pk=kredensial.pk),
            IdentitasPLKK.objects.get(kredensial=kredensial),
            IdentitasPemilik.objects.get(kredensial=kredensial),
        )


class HalamanIdentitasTests(IdentitasViewTestBase):
    def test_menampilkan_info_kredensial_dan_dua_bagian(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        for teks in ("DKI JAKARTA", "RS Alfa", "K001", "2026", "Draft", "A. Identitas PLKK", "Identitas Pemilik"):
            self.assertContains(response, teks)

    def test_memakai_istilah_formulir_resmi(self):
        response = self.client.get(self.url)
        for label in (
            "Nama",
            "Alamat",
            "Kode Pos",
            "Nomor Telepon",
            "Alamat e-mail",
            "NPWP",
            "Jenis",
            "Status Kepemilikan",
            "Nama dokter penanggung jawab",
            "Nomor telepon dokter penanggung jawab",
            "Nama Pemilik/Pimpinan",
            "Nomor Telepon/Handphone",
        ):
            self.assertContains(response, label)

    def test_nama_dari_faskes_dan_tidak_ada_input_nama_atau_kode(self):
        response = self.client.get(self.url)

        self.assertContains(response, 'id="nama-plkk">RS Alfa<')
        for nama_input in ("nama", "kode_faskes", "faskes", "plkk-nama", "plkk-kode_faskes", "plkk-kredensial"):
            self.assertNotContains(response, f'name="{nama_input}"')

    def test_pilihan_jenis_dan_kepemilikan_hanya_yang_resmi(self):
        response = self.client.get(self.url)

        self.assertContains(response, 'name="plkk-jenis"', count=2)
        self.assertContains(response, 'name="plkk-status_kepemilikan"', count=3)
        for label in ("Rumah sakit umum", "Rumah sakit khusus", "Pemerintah pusat", "Pemerintah daerah", "Swasta"):
            self.assertContains(response, f"<span>{label}</span>")

    def test_tanda_wajib_dan_tombol_simpan_draft_sebagai_default(self):
        response = self.client.get(self.url)
        html = response.content.decode()

        self.assertContains(response, 'title="Wajib diisi saat Simpan &amp; Lanjutkan"', count=10)
        # Tombol pertama dalam DOM menjadi tombol bawaan saat Enter: harus Simpan Draft.
        self.assertLess(html.index('value="simpan_draft"'), html.index('value="simpan_lanjut"'))
        self.assertContains(response, "Simpan Draft")
        self.assertContains(response, "Simpan &amp; Lanjutkan")

    def test_stepper_identitas_aktif_semua_langkah_tersedia(self):
        response = self.client.get(self.url)

        langkah = response.context["langkah"]
        self.assertEqual(
            [l["label"] for l in langkah],
            ["Identitas", "Legalitas", "SDM", "Sarana & Prasarana", "Aspek Lainnya", "Review"],
        )
        self.assertEqual([l["tersedia"] for l in langkah], [True] * 6)  # Tahap 7: Review tersedia
        self.assertEqual([l["aktif"] for l in langkah], [True] + [False] * 5)
        self.assertEqual(langkah[5]["keterangan"], "Belum siap dinilai")
        self.assertNotContains(response, "Belum tersedia")
        self.assertNotContains(response, 'aria-disabled="true"')
        self.assertContains(response, 'aria-current="step"', count=1)
        self.assertContains(response, f'href="{self.url_legalitas}"')
        self.assertContains(response, f'href="{self.url_detail}sdm/"')  # Tahap 4: halaman SDM tersedia
        self.assertContains(response, f'href="{self.url_detail}sarana-prasarana/"')  # Tahap 5
        self.assertContains(response, f'href="{self.url_detail}aspek-lainnya/"')  # Tahap 6
        self.assertContains(response, f'href="{self.url_detail}review/"')  # Tahap 7
        for path in ("sarana", "lainnya"):  # tidak ada halaman dummy
            self.assertNotContains(response, f"/{path}/")

    def test_halaman_yang_tidak_ada_404(self):
        self.assertEqual(self.client.get(reverse("kredensial:identitas", args=[99999])).status_code, 404)


class SimpanDraftTests(IdentitasViewTestBase):
    def test_draft_kosong_berhasil_dan_tetap_di_halaman_identitas(self):
        response = self.kirim("simpan_draft", follow=True)

        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(pesan(response), [PESAN_DRAFT])
        kredensial, plkk, pemilik = self.muat()
        self.assertEqual(kredensial.status, StatusKredensial.DRAFT)
        self.assertEqual(plkk.field_kosong(), list(IdentitasPLKK.FIELD_WAJIB))

    def test_draft_sebagian_tersimpan_tanpa_mengubah_status(self):
        response = self.kirim(
            "simpan_draft",
            {"plkk-alamat": "Jl. Parsial 9", "plkk-jenis": "RUMAH_SAKIT_KHUSUS", "pemilik-nama_pemilik_pimpinan": "Bu A"},
            follow=True,
        )

        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        kredensial, plkk, pemilik = self.muat()
        self.assertEqual(kredensial.status, StatusKredensial.DRAFT)
        self.assertEqual((plkk.alamat, plkk.jenis), ("Jl. Parsial 9", "RUMAH_SAKIT_KHUSUS"))
        self.assertEqual(pemilik.nama_pemilik_pimpinan, "Bu A")
        self.assertEqual(plkk.nomor_telepon, "")
        self.assertFalse(kredensial.identitas_lengkap)
        # Halaman memuat ulang nilai yang tersimpan.
        self.assertContains(response, "Jl. Parsial 9")
        self.assertContains(response, 'value="RUMAH_SAKIT_KHUSUS" id="id_plkk-jenis_1" checked')

    def test_draft_dengan_email_tidak_valid_tidak_disimpan(self):
        response = self.kirim("simpan_draft", {"plkk-alamat": "Jl. X", "plkk-email": "bukan-email"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["form_plkk"].errors)
        self.assertEqual(pesan(response), ["Draft belum disimpan. Periksa kolom yang bertanda salah."])
        self.assertEqual(self.muat()[1].alamat, "")

    def test_draft_tidak_mengubah_status_in_progress(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)

        self.kirim("simpan_draft", {"plkk-alamat": "Jl. Sebagian"})

        kredensial, plkk, _ = self.muat()
        self.assertEqual(kredensial.status, StatusKredensial.IN_PROGRESS)
        self.assertEqual(plkk.alamat, "Jl. Sebagian")

    def test_aksi_tidak_dikenal_atau_kosong_dianggap_draft_dan_tidak_melanjutkan(self):
        for aksi in (None, "", "lanjut", "SIMPAN_LANJUT"):
            with self.subTest(aksi=aksi):
                response = self.kirim(aksi, IDENTITAS_LENGKAP)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, self.url)
                self.assertEqual(self.muat()[0].status, StatusKredensial.DRAFT)

    def test_nilai_tersimpan_sebagai_teks_dengan_angka_nol_di_depan(self):
        self.kirim("simpan_draft", {"plkk-kode_pos": "01234", "plkk-nomor_telepon": "0215550100"})

        response = self.client.get(self.url)

        self.assertContains(response, 'value="01234"')
        self.assertContains(response, 'value="0215550100"')


class SimpanLanjutkanTests(IdentitasViewTestBase):
    def test_kosong_ditolak_dengan_error_pada_isian_wajib(self):
        response = self.kirim("simpan_lanjut")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context["form_plkk"].errors), set(IdentitasPLKK.FIELD_WAJIB))
        self.assertEqual(set(response.context["form_pemilik"].errors), set(IdentitasPemilik.FIELD_WAJIB))
        self.assertIn("Identitas belum disimpan.", pesan(response)[0])
        self.assertContains(response, 'class="field__error"')
        self.assertEqual(self.muat()[0].status, StatusKredensial.DRAFT)

    def test_gagal_validasi_tidak_menyimpan_sebagian_dan_mempertahankan_isian(self):
        data = {**IDENTITAS_LENGKAP, "plkk-nama_dokter_penanggung_jawab": ""}

        response = self.kirim("simpan_lanjut", data)

        self.assertEqual(set(response.context["form_plkk"].errors), {"nama_dokter_penanggung_jawab"})
        self.assertContains(response, "Jl. Contoh No. 1")  # isian lain tidak hilang di layar
        kredensial, plkk, pemilik = self.muat()
        self.assertEqual((plkk.alamat, pemilik.nama_pemilik_pimpinan), ("", ""))  # tidak ada yang tersimpan
        self.assertEqual(kredensial.status, StatusKredensial.DRAFT)

    def test_lengkap_menyimpan_menaikkan_status_ke_in_progress_dan_menuju_legalitas(self):
        response = self.kirim("simpan_lanjut", IDENTITAS_LENGKAP, follow=True)

        self.assertEqual(response.redirect_chain, [(self.url_legalitas, 302)])
        self.assertEqual(pesan(response), [PESAN_LANJUT])
        self.assertContains(response, "A. Aspek Legalitas")
        kredensial, plkk, pemilik = self.muat()
        self.assertEqual(kredensial.status, StatusKredensial.IN_PROGRESS)
        self.assertTrue(kredensial.identitas_lengkap)
        self.assertEqual(plkk.alamat, "Jl. Contoh No. 1\nJakarta")
        self.assertEqual(plkk.kode_pos, "01234")
        self.assertEqual(plkk.npwp, "01.234.567.8-901.000")
        self.assertEqual((plkk.jenis, plkk.status_kepemilikan), ("RUMAH_SAKIT_UMUM", "SWASTA"))
        self.assertEqual(pemilik.nama_pemilik_pimpinan, "Pimpinan Contoh")
        # Ringkasan di halaman detail.
        response = self.client.get(self.url_detail)
        self.assertContains(response, "Jl. Contoh No. 1")
        self.assertContains(response, "Rumah sakit umum")
        self.assertContains(response, "Lengkap")
        self.assertContains(response, "Ubah Identitas")

    def test_email_opsional_untuk_menyelesaikan_identitas(self):
        data = {**IDENTITAS_LENGKAP, "plkk-email": "", "pemilik-email": ""}

        response = self.kirim("simpan_lanjut", data)

        self.assertRedirects(response, self.url_legalitas)
        self.assertEqual(self.muat()[0].status, StatusKredensial.IN_PROGRESS)

    def test_spasi_saja_dianggap_kosong(self):
        response = self.kirim("simpan_lanjut", {**IDENTITAS_LENGKAP, "plkk-alamat": "   "})
        self.assertEqual(set(response.context["form_plkk"].errors), {"alamat"})

    def test_pilihan_di_luar_formulir_resmi_ditolak(self):
        data = {**IDENTITAS_LENGKAP, "plkk-jenis": "RUMAH_SAKIT_JIWA", "plkk-status_kepemilikan": "BUMN"}

        response = self.kirim("simpan_lanjut", data)

        self.assertEqual(set(response.context["form_plkk"].errors), {"jenis", "status_kepemilikan"})
        self.assertEqual(self.muat()[1].jenis, "")

    def test_status_paling_jauh_in_progress_dan_tidak_pernah_completed(self):
        self.kirim("simpan_lanjut", IDENTITAS_LENGKAP)
        self.kirim("simpan_lanjut", {**IDENTITAS_LENGKAP, "plkk-alamat": "Jl. Baru 2"})  # diulang

        kredensial, plkk, _ = self.muat()
        self.assertEqual(kredensial.status, StatusKredensial.IN_PROGRESS)
        self.assertNotEqual(kredensial.status, StatusKredensial.COMPLETED)
        self.assertEqual(plkk.alamat, "Jl. Baru 2")

    def test_menuju_legalitas_dan_halaman_tahap_berikutnya(self):
        response = self.kirim("simpan_lanjut", IDENTITAS_LENGKAP)
        self.assertEqual(response.url, self.url_legalitas)
        self.assertEqual(self.client.get(self.url_legalitas).status_code, 200)
        self.assertEqual(self.client.get(f"{self.url_detail}sdm/").status_code, 200)  # tersedia sejak Tahap 4
        self.assertEqual(self.client.get(f"{self.url_detail}sarana-prasarana/").status_code, 200)  # Tahap 5
        self.assertEqual(self.client.get(f"{self.url_detail}review/").status_code, 200)  # Tahap 7
        for path in ("sarana", "lainnya"):
            self.assertEqual(self.client.get(f"{self.url_detail}{path}/").status_code, 404)


class IdentitasTerkunciTests(IdentitasViewTestBase):
    """Kredensial yang sudah melewati tahap pengisian tidak dapat diubah identitasnya."""

    # WAITING_SIGNED_DOCUMENT dan COMPLETED tetap dapat diedit (revisi data lalu export ulang; lihat
    # apps/export_pdf/tests/test_status_kredensial.py). READY_FOR_EXPORT belum dipakai alur mana pun dan tetap terkunci.
    STATUS_TERKUNCI = (StatusKredensial.READY_FOR_EXPORT,)

    def test_get_dan_post_dialihkan_ke_detail_tanpa_mengubah_data(self):
        for status in self.STATUS_TERKUNCI:
            with self.subTest(status=status):
                Kredensial.objects.filter(pk=self.kredensial.pk).update(status=status)

                get = self.client.get(self.url, follow=True)
                self.assertEqual(get.redirect_chain, [(self.url_detail, 302)])
                self.assertIn("tidak dapat diubah", pesan(get)[0])
                self.assertNotContains(get, "Isi Identitas")
                self.assertNotContains(get, "Ubah Identitas")

                post = self.kirim("simpan_lanjut", IDENTITAS_LENGKAP)
                self.assertRedirects(post, self.url_detail)
                kredensial, plkk, _ = self.muat()
                self.assertEqual(kredensial.status, status)
                self.assertEqual(plkk.alamat, "")

    def test_kredensial_lama_tetap_dapat_diedit_walau_faskes_kemudian_ditandai_bukan_rs(self):
        self.faskes.scope_rumah_sakit = "NON_RUMAH_SAKIT"
        self.faskes.save()

        response = self.kirim("simpan_draft", {"plkk-alamat": "Jl. Histori"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.muat()[1].alamat, "Jl. Histori")


class AksesAdminTests(IdentitasViewTestBase):
    def test_anonim_dialihkan_ke_login_dan_post_tidak_menyimpan(self):
        self.client.logout()
        masuk = reverse("accounts:login")

        for url in (self.url, self.url_detail):
            response = self.client.get(url)
            self.assertRedirects(response, f"{masuk}?next={url}", fetch_redirect_response=False)

        response = self.client.post(self.url, {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP})
        self.assertRedirects(response, f"{masuk}?next={self.url}", fetch_redirect_response=False)
        kredensial, plkk, _ = self.muat()
        self.assertEqual((kredensial.status, plkk.alamat), (StatusKredensial.DRAFT, ""))

    def test_user_non_admin_dikeluarkan_dan_tidak_dapat_menyimpan(self):
        bukan_admin = get_user_model().objects.create_user("biasa", password="x", is_staff=False)
        self.client.force_login(bukan_admin)

        for response in (
            self.client.get(self.url),
            self.client.post(self.url, {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP}),
        ):
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.url.startswith(reverse("accounts:login")))
            self.client.force_login(bukan_admin)  # sesi dicabut pada permintaan sebelumnya
        self.assertEqual(self.muat()[1].alamat, "")


class ManipulasiPostTests(IdentitasViewTestBase):
    def test_faskes_kode_nama_status_dan_periode_tidak_dapat_dimanipulasi_lewat_post(self):
        lain = self.buat_faskes("K002", "RS Beta")
        k_lain = self.buat_kredensial(faskes=lain)
        data = {
            **IDENTITAS_LENGKAP,
            "faskes": lain.pk,
            "kode_faskes": "PALSU-1",
            "nama": "RS PALSU",
            "nama_faskes": "RS PALSU",
            "nama_faskes_snapshot": "RS PALSU",
            "kode_faskes_snapshot": "PALSU-1",
            "wilayah_snapshot": "WILAYAH PALSU",
            "status": "COMPLETED",
            "periode": 1999,
            "versi": 9,
            "kredensial": k_lain.pk,
            "plkk-kredensial": k_lain.pk,
            "pemilik-kredensial": k_lain.pk,
            "plkk-id": 1,
        }

        response = self.kirim("simpan_lanjut", data)

        self.assertRedirects(response, self.url_legalitas)
        kredensial, plkk, pemilik = self.muat()
        self.assertEqual(kredensial.faskes, self.faskes)
        self.assertEqual(
            (kredensial.nama_faskes_snapshot, kredensial.kode_faskes_snapshot, kredensial.wilayah_snapshot),
            ("RS Alfa", "K001", "DKI JAKARTA"),
        )
        self.assertEqual((kredensial.periode, kredensial.versi), (2026, 1))
        self.assertEqual(kredensial.status, StatusKredensial.IN_PROGRESS)  # bukan COMPLETED
        # Identitas tetap milik kredensial ini; kredensial faskes lain tidak tersentuh.
        self.assertEqual(plkk.kredensial_id, self.kredensial.pk)
        self.assertEqual(pemilik.kredensial_id, self.kredensial.pk)
        self.assertEqual(self.muat(k_lain)[1].alamat, "")
        self.assertEqual(self.muat(k_lain)[0].status, StatusKredensial.DRAFT)

    def test_kode_faskes_pada_halaman_selalu_mengikuti_faskes_kredensial(self):
        lain = self.buat_faskes("K002", "RS Beta")
        k_lain = self.buat_kredensial(faskes=lain)

        for kredensial, nama, kode in ((self.kredensial, "RS Alfa", "K001"), (k_lain, "RS Beta", "K002")):
            response = self.client.get(reverse("kredensial:identitas", args=[kredensial.pk]))
            self.assertContains(response, f'id="nama-plkk">{nama}<')
            self.assertContains(response, f'<dd class="mono">{kode}</dd>')


class IsolasiAntarKredensialTests(IdentitasViewTestBase):
    def test_identitas_dan_tampilan_dua_faskes_tidak_tercampur(self):
        lain = self.buat_faskes("K002", "RS Beta")
        k_lain = self.buat_kredensial(faskes=lain)
        url_lain = reverse("kredensial:identitas", args=[k_lain.pk])

        self.kirim("simpan_lanjut", IDENTITAS_LENGKAP)
        self.client.post(
            url_lain,
            {
                "aksi": "simpan_draft",
                "plkk-alamat": "Jl. Milik Beta",
                "pemilik-nama_pemilik_pimpinan": "Pimpinan Beta",
            },
        )

        _, plkk_a, pemilik_a = self.muat()
        _, plkk_b, pemilik_b = self.muat(k_lain)
        self.assertEqual((plkk_a.alamat, pemilik_a.nama_pemilik_pimpinan), ("Jl. Contoh No. 1\nJakarta", "Pimpinan Contoh"))
        self.assertEqual((plkk_b.alamat, pemilik_b.nama_pemilik_pimpinan), ("Jl. Milik Beta", "Pimpinan Beta"))

        halaman_a = self.client.get(self.url_detail)
        halaman_b = self.client.get(reverse("kredensial:detail", args=[k_lain.pk]))
        self.assertContains(halaman_a, "Jl. Contoh No. 1")
        self.assertNotContains(halaman_a, "Jl. Milik Beta")
        self.assertNotContains(halaman_a, "RS Beta")
        self.assertContains(halaman_b, "Jl. Milik Beta")
        self.assertNotContains(halaman_b, "Jl. Contoh No. 1")
        self.assertNotContains(halaman_b, "RS Alfa")

    def test_satu_faskes_beberapa_periode_tidak_berbagi_identitas(self):
        k_2027 = self.buat_kredensial(periode=2027)

        self.kirim("simpan_draft", {"plkk-alamat": "Jl. Tahun 2026"})

        self.assertEqual(self.muat(k_2027)[1].alamat, "")
        self.assertEqual(self.muat()[1].alamat, "Jl. Tahun 2026")


class HalamanDetailTests(IdentitasViewTestBase):
    def test_detail_menampilkan_info_stepper_dan_identitas_kosong(self):
        response = self.client.get(self.url_detail)

        self.assertEqual(response.status_code, 200)
        for teks in ("DKI JAKARTA", "RS Alfa", "K001", "2026", "Draft", "A. Identitas PLKK", "Identitas Pemilik", "Isi Identitas"):
            self.assertContains(response, teks)
        self.assertContains(response, f'href="{self.url}"')  # langkah Identitas dapat dibuka
        self.assertContains(response, "Belum lengkap")
        self.assertNotContains(response, "Belum tersedia")  # Tahap 7: Review tersedia
        self.assertContains(response, "Belum siap dinilai")
        self.assertContains(response, f'href="{reverse("kredensial:review", args=[self.kredensial.pk])}"')
        self.assertEqual(response.context["langkah"][0]["aktif"], False)

    def test_detail_memakai_snapshot_dan_memberi_catatan_bila_master_berubah(self):
        self.faskes.nama_faskes = "RS Nama Baru"
        self.faskes.save()

        response = self.client.get(self.url_detail)

        self.assertContains(response, "RS Alfa")
        self.assertContains(response, "Data master faskes saat ini berbeda")
        self.assertContains(response, "RS Nama Baru")  # hanya di catatan perbedaan master
        self.assertEqual(self.muat()[0].nama_faskes_snapshot, "RS Alfa")
