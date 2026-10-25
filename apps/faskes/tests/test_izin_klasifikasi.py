"""`manage.py kelola_izin_klasifikasi`: default dry-run, identitas Google terverifikasi wajib, tanpa pembuatan akun / izin
massal, konfirmasi database, log audit append-only, dan efek nyata pada akses pengelolaan. Semua data fiktif."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.faskes import izin, klasifikasi
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, LogIzinKlasifikasi, LogKlasifikasiAppendOnlyError, Wilayah

DOMAIN = "bpjsketenagakerjaan.go.id"
EMAIL = f"petugas.satu@{DOMAIN}"
WAJIB = {"alasan": "Petugas verifikasi Kanwil uji.", "persetujuan": "MEMO-UJI-001", "operator": "Operator Uji"}


def akun_google(email=EMAIL, **ubah):
    """Akun seperti hasil Login Google aplikasi (apps.accounts.oauth.user_untuk_email) yang sudah pernah login."""
    user = get_user_model()(username=email, email=email, is_active=True)
    user.set_unusable_password()
    user.last_login = timezone.now()
    for k, v in ubah.items():
        setattr(user, k, v)
    user.save()
    return user


@override_settings(AUTH_DOMAIN_DIIZINKAN=DOMAIN)
class KelolaIzinTests(TestCase):
    def jalankan(self, *args, **opts):
        out = StringIO()
        call_command("kelola_izin_klasifikasi", *args, stdout=out, **opts)
        return out.getvalue()

    def terapkan(self, aksi="beri", email=EMAIL, **ubah):
        return self.jalankan(aksi, email=email, terapkan=True, konfirmasi_database=str(connection.settings_dict["NAME"]),
                             **{**WAJIB, **ubah})

    def punya(self, user):
        return klasifikasi.punya_izin_eksplisit(user)

    def test_default_dry_run_tidak_menulis(self):
        user = akun_google()
        out = self.jalankan("beri", email=EMAIL, **WAJIB)
        self.assertIn("DRY-RUN", out)
        self.assertFalse(self.punya(user))
        self.assertFalse(LogIzinKlasifikasi.objects.exists())

    def test_beri_lalu_cabut_tercatat_dan_idempoten(self):
        user = akun_google()
        out = self.terapkan(email=EMAIL.upper())  # email dinormalisasi huruf kecil
        self.assertIn("Izin klasifikasi diberikan", out)
        self.assertTrue(self.punya(user))
        log = LogIzinKlasifikasi.objects.get()
        self.assertEqual((log.aksi, log.petugas, log.petugas_username, log.petugas_email), ("BERI", user, EMAIL, EMAIL))
        self.assertEqual((log.alasan, log.persetujuan, log.operator), tuple(WAJIB.values()))

        self.assertIn("tidak ada perubahan", self.terapkan())
        self.assertEqual(LogIzinKlasifikasi.objects.count(), 1)

        self.assertIn("Izin klasifikasi dicabut", self.terapkan("cabut", alasan="Mutasi."))
        self.assertFalse(self.punya(user))
        self.assertEqual(list(LogIzinKlasifikasi.objects.order_by("pk").values_list("aksi", flat=True)), ["BERI", "CABUT"])
        self.assertIn("tidak ada perubahan", self.terapkan("cabut"))
        self.assertEqual(LogIzinKlasifikasi.objects.count(), 2)

    def test_tidak_pernah_membuat_akun_dari_email(self):
        with self.assertRaisesMessage(CommandError, "tidak membuat akun"):
            self.terapkan()
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(LogIzinKlasifikasi.objects.exists())

    def test_identitas_belum_terverifikasi_ditolak(self):
        User = get_user_model()
        kasus = {
            "belum pernah login": lambda: akun_google(last_login=None),
            "nonaktif": lambda: akun_google(is_active=False),
            "domain lain": lambda: akun_google(email="orang@gmail.com"),
            "subdomain tiruan": lambda: akun_google(email=f"orang@x.{DOMAIN}"),
            "email tidak sama dengan username": lambda: akun_google(email=f"lain@{DOMAIN}", username=EMAIL),
        }
        for nama, buat in kasus.items():
            with self.subTest(kasus=nama):
                user = buat()
                with self.assertRaisesMessage(CommandError, "Izin tidak diberikan"):
                    self.terapkan(email=user.username)
                self.assertFalse(self.punya(user))
                user.delete()
        # Akun berpassword lokal (mis. admin demo / akun buatan shell) bukan akun Login Google.
        lokal = User.objects.create_user(EMAIL, email=EMAIL, password="x")
        lokal.last_login = timezone.now()
        lokal.save()
        with self.assertRaisesMessage(CommandError, "password lokal"):
            self.terapkan()
        superuser = User.objects.create_superuser("admin", password="x")
        with self.assertRaisesMessage(CommandError, "Izin tidak diberikan"):
            self.terapkan(email="admin")
        self.assertFalse(self.punya(superuser))
        self.assertFalse(LogIzinKlasifikasi.objects.exists())

    def test_aktor_sistem_tidak_dapat_diberi_izin(self):
        from apps.accounts.aktor import get_system_actor

        sistem = get_system_actor()
        with self.assertRaises(CommandError):
            self.terapkan(email=sistem.username)
        self.assertFalse(self.punya(sistem))

    def test_isian_wajib_dan_konfirmasi_database(self):
        akun_google()
        for kosong in ("alasan", "persetujuan", "operator"):
            with self.subTest(kosong=kosong), self.assertRaises(CommandError):
                self.terapkan(**{kosong: "   "})
        with self.assertRaisesMessage(CommandError, "konfirmasi-database"):
            self.jalankan("beri", email=EMAIL, terapkan=True, **WAJIB)
        with self.assertRaisesMessage(CommandError, "konfirmasi-database"):
            self.jalankan("beri", email=EMAIL, terapkan=True, konfirmasi_database="neondb", **WAJIB)
        with self.assertRaises(CommandError):
            self.jalankan("beri", email=EMAIL, konfirmasi_database="x", **WAJIB)  # konfirmasi tanpa --terapkan
        self.assertFalse(LogIzinKlasifikasi.objects.exists())

    def test_daftar_baca_saja_dan_superuser_tidak_otomatis(self):
        user = akun_google()
        self.terapkan()
        grup_user = akun_google(f"petugas.dua@{DOMAIN}")
        grup = Group.objects.create(name="Petugas Klasifikasi")
        grup.permissions.add(izin.izin_klasifikasi())
        grup_user.groups.add(grup)
        get_user_model().objects.create_superuser("root", password="x")
        jumlah_log = LogIzinKlasifikasi.objects.count()
        out = self.jalankan("daftar")
        self.assertIn(f"{user.username}\tvia langsung", out)
        self.assertIn(f"{grup_user.username}\tvia grup", out)
        self.assertIn("TIDAK otomatis", out)
        self.assertEqual(LogIzinKlasifikasi.objects.count(), jumlah_log)
        # Cabut izin langsung tidak menghapus izin lewat grup: diperingatkan.
        grup_user.user_permissions.add(izin.izin_klasifikasi())
        self.assertIn("lewat grup", self.terapkan("cabut", email=grup_user.username))

    def test_log_izin_append_only_dan_constraint(self):
        akun_google()
        self.terapkan()
        log = LogIzinKlasifikasi.objects.get()
        log.alasan = "diubah"
        with self.assertRaises(LogKlasifikasiAppendOnlyError):
            log.save()
        with self.assertRaises(LogKlasifikasiAppendOnlyError):
            log.delete()
        with self.assertRaises(LogKlasifikasiAppendOnlyError):
            LogIzinKlasifikasi.objects.all().delete()
        dasar = {"aksi": "BERI", "petugas": log.petugas, "petugas_username": "x", "petugas_email": "",
                 "alasan": "a", "persetujuan": "p", "operator": "o"}
        for kolom, nilai in (("aksi", "SEMUA"), ("alasan", ""), ("persetujuan", ""), ("operator", ""), ("petugas_username", "")):
            with self.subTest(kolom=kolom), self.assertRaises(IntegrityError), transaction.atomic():
                LogIzinKlasifikasi.objects.create(**{**dasar, kolom: nilai})

    @override_settings(KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True, AUTH_WAJIB=True)
    def test_ujung_ke_ujung_izin_dari_command_membuka_lalu_menutup_pengelolaan(self):
        wilayah = Wilayah.objects.create(nama="WILAYAH UJI")
        kantor = KantorCabang.objects.create(wilayah=wilayah, nama="KANTOR UJI")
        faskes = Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes="UJI-001", nama_faskes="FASKES FIKTIF")
        user = akun_google()
        self.client.force_login(user)
        url = reverse("faskes:klasifikasi", args=[faskes.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.terapkan()
        self.assertEqual(self.client.get(url).status_code, 200)
        data = {"jenis": JenisFaskes.KLINIK, "alasan": "Izin operasional fiktif.", "jenis_diharapkan": JenisFaskes.BELUM_DIVERIFIKASI,
                "log_diharapkan": 0, "asal": klasifikasi.ASAL_PENGELOLAAN}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(faskes.log_klasifikasi.get().aktor, user)
        self.terapkan("cabut")
        self.assertEqual(self.client.get(url).status_code, 403)

    @override_settings(AUTH_WAJIB=False)
    def test_peringatan_bila_login_belum_wajib(self):
        akun_google()
        self.assertIn("AUTH_WAJIB=False", self.jalankan("beri", email=EMAIL, **WAJIB))
