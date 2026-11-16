"""Perintah `siapkan_akun_monitoring`: sandi acak tidak pernah dicetak, disimpan sebagai hash standar Django, berkas aman, penolakan
jalur/akun berbahaya, dan alur lengkap provisioning -> masuk -> dashboard. Semua nama dan sandi fiktif; tidak ada akun nyata."""

import os
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import Permission
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .base import SANDI_BIASA

User = get_user_model()
NAMA = "pemantau-provisioning"
PRODUCTION = dict(AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True)


class PerintahBase(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="plkk-uji-sandi-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.berkas = self.folder / "sandi.txt"

    def jalankan(self, *argumen, **kwargs):
        keluar, galat = StringIO(), StringIO()
        call_command("siapkan_akun_monitoring", *argumen, stdout=keluar, stderr=galat, **kwargs)
        return keluar.getvalue(), galat.getvalue()

    def sandi_berkas(self):
        return self.berkas.read_text(encoding="ascii").strip()


@override_settings(**PRODUCTION)
class ProvisioningTests(PerintahBase):
    def test_akun_baru_dengan_sandi_acak_ke_berkas(self):
        keluar, galat = self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas))
        sandi = self.sandi_berkas()
        user = User.objects.get(username=NAMA)
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertTrue(user.user_permissions.filter(content_type__app_label="monitoring", codename="akses_monitoring").exists())
        self.assertGreaterEqual(len(sandi), 30)  # token_urlsafe(24) = 32 karakter
        self.assertTrue(user.check_password(sandi))
        # Disimpan hanya sebagai hash standar Django (PBKDF2), bukan teks asli.
        self.assertTrue(user.password.startswith("pbkdf2_sha256$"))
        self.assertNotIn(sandi, user.password)
        # Sandi tidak pernah tercetak.
        self.assertNotIn(sandi, keluar)
        self.assertNotIn(sandi, galat)
        # Perintah mencetak path yang sudah di-resolve (di Windows nama pendek 8.3 di TEMP menjadi nama panjang).
        self.assertIn(str(self.berkas.resolve()), keluar)

    def test_sandi_acak_berbeda_setiap_kali(self):
        self.jalankan("--username", "pemantau-satu", "--berkas-sandi", str(self.folder / "a.txt"))
        self.jalankan("--username", "pemantau-dua", "--berkas-sandi", str(self.folder / "b.txt"))
        self.assertNotEqual((self.folder / "a.txt").read_text(), (self.folder / "b.txt").read_text())

    @skipUnless(os.name == "posix", "izin 0600 hanya bermakna di POSIX")
    def test_berkas_sandi_izin_0600(self):
        self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas))
        self.assertEqual(self.berkas.stat().st_mode & 0o777, 0o600)

    def test_alur_lengkap_provisioning_masuk_dashboard_keluar(self):
        self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas))
        klien = Client()
        r = klien.post(reverse("monitoring:masuk"), {"username": NAMA, "password": self.sandi_berkas()})
        self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 200)
        klien.post(reverse("monitoring:keluar"))
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 302)

    def test_username_bawaan_plkkmonitor(self):
        self.jalankan("--berkas-sandi", str(self.berkas))
        self.assertTrue(User.objects.filter(username="plkkmonitor").exists())

    def test_izin_dibuat_ulang_bila_post_migrate_belum_berjalan(self):
        Permission.objects.filter(content_type__app_label="monitoring").delete()
        self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas))
        self.assertTrue(User.objects.get(username=NAMA).user_permissions.filter(codename="akses_monitoring").exists())

    def test_sandi_dari_variabel_lingkungan_tidak_dicetak(self):
        sandi = "Env-Fiktif-Panjang-Acak-31415!"  # tanpa kata tebakan umum (kata "sandi" kini sengaja ditolak)
        with mock.patch.dict(os.environ, {"SANDI_UJI_ENV": sandi}):
            keluar, galat = self.jalankan("--username", NAMA, "--sandi-dari-env", "SANDI_UJI_ENV")
        self.assertTrue(User.objects.get(username=NAMA).check_password(sandi))
        self.assertNotIn(sandi, keluar + galat)
        self.assertNotIn("SANDI_UJI_ENV=", keluar + galat)


@override_settings(**PRODUCTION)
class AkunSudahAdaTests(PerintahBase):
    def setUp(self):
        super().setUp()
        self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas))
        self.sandi_lama = self.sandi_berkas()

    def test_menjalankan_ulang_tidak_mengubah_sandi(self):
        keluar, _ = self.jalankan("--username", NAMA)
        self.assertIn("sandi tidak diubah", keluar)
        self.assertTrue(User.objects.get(username=NAMA).check_password(self.sandi_lama))

    def test_sandi_baru_tanpa_reset_ditolak(self):
        with self.assertRaisesMessage(CommandError, "--reset-sandi"):
            self.jalankan("--username", NAMA, "--berkas-sandi", str(self.folder / "lain.txt"))
        self.assertFalse((self.folder / "lain.txt").exists())
        self.assertTrue(User.objects.get(username=NAMA).check_password(self.sandi_lama))

    def test_reset_mengganti_sandi_mengaktifkan_kembali_dan_mengakhiri_sesi_lama(self):
        klien = Client()
        klien.post(reverse("monitoring:masuk"), {"username": NAMA, "password": self.sandi_lama})
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 200)
        User.objects.filter(username=NAMA).update(is_active=False)

        baru = self.folder / "baru.txt"
        keluar, _ = self.jalankan("--username", NAMA, "--reset-sandi", "--berkas-sandi", str(baru))
        sandi_baru = baru.read_text().strip()
        user = User.objects.get(username=NAMA)
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(sandi_baru))
        self.assertFalse(check_password(self.sandi_lama, user.password))
        self.assertNotIn(sandi_baru, keluar)
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 302)  # sesi lama tidak berlaku

    def test_reset_untuk_akun_yang_tidak_ada_ditolak(self):
        with self.assertRaisesMessage(CommandError, "sudah ada"):
            self.jalankan("--username", "belum-ada", "--reset-sandi", "--berkas-sandi", str(self.folder / "x.txt"))

    def test_nonaktifkan_menutup_akses(self):
        klien = Client()
        klien.post(reverse("monitoring:masuk"), {"username": NAMA, "password": self.sandi_lama})
        self.jalankan("--username", NAMA, "--nonaktifkan")
        self.assertFalse(User.objects.get(username=NAMA).is_active)
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 302)
        r = Client().post(reverse("monitoring:masuk"), {"username": NAMA, "password": self.sandi_lama})
        self.assertEqual(r.status_code, 200)

    def test_cek_hanya_membaca_dan_tidak_mencetak_sandi(self):
        sebelum = list(User.objects.filter(username=NAMA).values())
        keluar, galat = self.jalankan("--username", NAMA, "--cek")
        self.assertIn("aktif=True", keluar)
        self.assertIn("izin monitoring eksplisit=True", keluar)
        self.assertNotIn(self.sandi_lama, keluar + galat)
        self.assertNotIn("pbkdf2", keluar + galat)  # hash pun tidak ditampilkan
        self.assertEqual(list(User.objects.filter(username=NAMA).values()), sebelum)
        self.assertIn("belum ada", self.jalankan("--username", "tidak-ada", "--cek")[0])


@override_settings(**PRODUCTION)
class PenolakanTests(PerintahBase):
    def test_berkas_di_dalam_folder_proyek_ditolak(self):
        for jalur in (Path(settings.BASE_DIR) / "sandi.txt", Path(settings.BASE_DIR) / "docs" / "sandi.txt"):
            with self.subTest(jalur=jalur):
                with self.assertRaisesMessage(CommandError, "folder proyek"):
                    self.jalankan("--username", NAMA, "--berkas-sandi", str(jalur))
        self.assertFalse(User.objects.filter(username=NAMA).exists())

    def test_berkas_yang_sudah_ada_tidak_ditimpa(self):
        self.berkas.write_text("jangan-ditimpa")
        with self.assertRaisesMessage(CommandError, "sudah ada"):
            self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas))
        self.assertEqual(self.berkas.read_text(), "jangan-ditimpa")
        self.assertFalse(User.objects.filter(username=NAMA).exists())

    def test_jalur_relatif_dan_folder_tidak_ada_ditolak(self):
        with self.assertRaisesMessage(CommandError, "absolut"):
            self.jalankan("--username", NAMA, "--berkas-sandi", "sandi.txt")
        with self.assertRaisesMessage(CommandError, "belum ada"):
            self.jalankan("--username", NAMA, "--berkas-sandi", str(self.folder / "tidak-ada" / "sandi.txt"))

    def test_tanpa_sumber_sandi_ditolak(self):
        with self.assertRaisesMessage(CommandError, "sumber sandi"):
            self.jalankan("--username", NAMA)
        self.assertFalse(User.objects.filter(username=NAMA).exists())

    def test_dua_sumber_sandi_sekaligus_ditolak(self):
        with self.assertRaises(CommandError):
            self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas), "--sandi-dari-env", "X")

    def test_sandi_lemah_dari_env_ditolak_tanpa_mencetak(self):
        lemah_semua = (
            "", "pendek123", "1234567890123456",
            "password12345678",                 # regresi: lolos validator bawaan Django, kini ditolak kata tebakan umum
            "Sandi-Kantor-Cabang-2027!",        # kata "sandi"
            "Bpjs-Ketenagakerjaan-2026!",       # kata "bpjs"
            "Pemantau-Provisioning-9876!",      # memuat username akun
            "aaaaaaaaaaaaaaaaaaaaaaaa",         # < 8 karakter berbeda
            "hanyahurufkecilpanjang",           # satu jenis karakter dan < 24 karakter
        )
        for lemah in lemah_semua:
            with self.subTest(lemah=lemah), mock.patch.dict(os.environ, {"SANDI_LEMAH": lemah}):
                with self.assertRaises(CommandError) as ctx:
                    self.jalankan("--username", NAMA, "--sandi-dari-env", "SANDI_LEMAH")
                if lemah:
                    self.assertNotIn(lemah, str(ctx.exception))  # alasan ditolak tidak mengutip sandi
                self.assertFalse(User.objects.filter(username=NAMA).exists())

    def test_sandi_kuat_dari_env_diterima_termasuk_frasa_panjang(self):
        for kuat in ("Env-Fiktif-Panjang-Acak-31415!", "kuda biru melompat tinggi sekali"):
            with self.subTest(kuat=kuat), mock.patch.dict(os.environ, {"SANDI_KUAT": kuat}):
                keluar, galat = self.jalankan("--username", NAMA, "--sandi-dari-env", "SANDI_KUAT")
                self.assertTrue(User.objects.get(username=NAMA).check_password(kuat))
                self.assertNotIn(kuat, keluar + galat)
                User.objects.filter(username=NAMA).delete()

    def test_username_aktor_sistem_dan_tidak_valid_ditolak(self):
        for nama in ("system-demo", "ab", "nama dengan spasi", "x" * 200, "<script>"):
            with self.subTest(nama=nama), self.assertRaises(CommandError):
                self.jalankan("--username", nama, "--berkas-sandi", str(self.folder / "t.txt"))
        self.assertFalse((self.folder / "t.txt").exists())

    def test_akun_staff_atau_superuser_tidak_dipakai_ulang(self):
        User.objects.create_superuser("root-uji", password=SANDI_BIASA)
        User.objects.create_user("staf-uji", password=SANDI_BIASA, is_staff=True)
        for nama in ("root-uji", "staf-uji"):
            with self.subTest(nama=nama), self.assertRaisesMessage(CommandError, "staff/superuser"):
                self.jalankan("--username", nama, "--reset-sandi", "--berkas-sandi", str(self.folder / f"{nama}.txt"))
            self.assertTrue(User.objects.get(username=nama).check_password(SANDI_BIASA))
            self.assertFalse(User.objects.get(username=nama).user_permissions.filter(codename="akses_monitoring").exists())

    def test_berkas_dihapus_bila_penyimpanan_akun_gagal(self):
        with mock.patch.object(User, "save", side_effect=RuntimeError("gagal simpan")):
            with self.assertRaises(RuntimeError):
                self.jalankan("--username", NAMA, "--berkas-sandi", str(self.berkas))
        self.assertFalse(self.berkas.exists())  # tidak ada sandi yatim yang berlaku untuk akun yang tidak jadi
        self.assertFalse(User.objects.filter(username=NAMA).exists())

    def test_tidak_ada_sandi_atau_username_default_di_kode_sumber(self):
        akar = Path(settings.BASE_DIR) / "apps" / "monitoring"
        for berkas in list(akar.rglob("*.py")) + list(akar.rglob("*.html")):
            if "tests" in berkas.parts:
                continue
            isi = berkas.read_text(encoding="utf-8")
            self.assertNotRegex(isi, r"(?i)(password|sandi)\s*=\s*['\"][^'\"]{6,}['\"]", berkas.name)
