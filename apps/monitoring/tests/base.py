"""Fixture SINTETIS untuk test monitoring (semua nama/akun/sandi fiktif; tidak ada data Production)."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse

from apps.faskes.models import Faskes, KantorCabang, NAMA_WILAYAH_DEMO, SumberFaskes, Wilayah
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.plkb.models import KredensialPLKB

SANDI_UJI = "Sandi-Uji-Fiktif-Panjang-7391!"
SANDI_BIASA = "Sandi-Biasa-Fiktif-Panjang-5512!"
USERNAME_MONITOR = "pemantau-uji"


def akun(username=USERNAME_MONITOR, sandi=SANDI_UJI, *, izin=True, **kwargs):
    """Akun uji; `izin=True` memberi izin monitoring eksplisit seperti yang dilakukan perintah provisioning."""
    User = get_user_model()
    user = User.objects.create_user(username=username, password=sandi, **kwargs)
    if izin:
        user.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="akses_monitoring"))
    return user


def masuk(klien, username=USERNAME_MONITOR, sandi=SANDI_UJI, **extra):
    """Masuk lewat halaman masuk sungguhan (CSRF, pembatas, sesi) dan kembalikan responsnya."""
    return klien.post(reverse("monitoring:masuk"), {"username": username, "password": sandi}, **extra)


class DataMonitoring:
    """Mixin: dua wilayah nyata (satu dengan dua kantor), satu wilayah demo, faskes master, dan helper pengajuan."""

    @classmethod
    def siapkan_data(cls):
        cls.w_a = Wilayah.objects.create(nama="KANWIL UJI A")
        cls.w_b = Wilayah.objects.create(nama="KANWIL UJI B")
        cls.w_demo = Wilayah.objects.create(nama=NAMA_WILAYAH_DEMO)
        cls.k_a1 = KantorCabang.objects.create(wilayah=cls.w_a, nama="CABANG UJI A1")
        cls.k_a2 = KantorCabang.objects.create(wilayah=cls.w_a, nama="CABANG UJI A2")
        cls.k_b1 = KantorCabang.objects.create(wilayah=cls.w_b, nama="CABANG UJI B1")
        cls.k_demo = KantorCabang.objects.create(wilayah=cls.w_demo, nama="CABANG DEMO")
        cls.rs_1 = cls.faskes("RS-001", "RS Sintetis Alfa", cls.w_a, cls.k_a1)
        cls.rs_2 = cls.faskes("RS-002", "RS Sintetis Beta", cls.w_a, cls.k_a2)
        cls.klinik = cls.faskes("KL-001", "Klinik Sintetis Gamma", cls.w_b, cls.k_b1)
        cls.baru = cls.faskes("BARU-0001", "Klinik Baru Sintetis", cls.w_b, cls.k_b1, sumber=SumberFaskes.FASKES_BARU)
        cls.demo = cls.faskes("DEMO-001", "RS Demo Fiktif", cls.w_demo, cls.k_demo)

    @staticmethod
    def faskes(kode, nama, wilayah, kantor, **kwargs):
        return Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes=kode, nama_faskes=nama, **kwargs)

    @staticmethod
    def rs(faskes, versi=1, periode=2027, status=StatusKredensial.DRAFT):
        return Kredensial.objects.create(faskes=faskes, periode=periode, versi=versi, status=status)

    @staticmethod
    def pratama(faskes, versi=1, periode=2027, status=StatusKredensial.DRAFT):
        return Kredensial.objects.create(faskes=faskes, periode=periode, versi=versi, status=status, jenis_formulir="PRATAMA",
                                         jenis_faskes_snapshot="KLINIK")

    @staticmethod
    def faskes_baru(faskes, versi=1, periode=2027, formulir="RS", status=StatusKredensial.DRAFT):
        extra = {"jenis_faskes_snapshot": "RUMAH_SAKIT" if formulir == "RS" else "KLINIK"}
        return Kredensial.objects.create(faskes=faskes, periode=periode, versi=versi, status=status, jenis_formulir=formulir,
                                         dasar_formulir="FASKES_BARU", **extra)

    @staticmethod
    def plkb(wilayah, kantor, nama, nomor=1, periode=2027, selesai=False, revisi=0):
        return KredensialPLKB.objects.create(wilayah=wilayah, kantor=kantor, nama=nama, periode=periode, nomor_pengajuan=nomor,
                                             selesai=selesai, revisi=revisi)
