from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.test.utils import override_settings
from apps.faskes import klasifikasi
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, Wilayah
from apps.kredensial.services import buat_kredensial


class Command(BaseCommand):
    help = "Enam faskes dan tujuh histori SINTETIS; hanya direktori disposable launcher PR25."

    @transaction.atomic
    def handle(self, *args, **options):
        if (not getattr(settings, "PRATAMA_LOCAL_ISOLATED", False) or connection.vendor != "sqlite"
                or Path(connection.settings_dict["NAME"]).resolve() != settings.PRATAMA_LOCAL_DIRECTORY / "pratama.sqlite3"):
            raise CommandError("Seed hanya diizinkan pada SQLite disposable PR25.")
        if Faskes.objects.exists():
            raise CommandError("Seed hanya untuk database baru dan kosong; data existing tidak disentuh.")
        wilayah = Wilayah.objects.create(nama="DEMO SINTETIS PR25")
        kantor = KantorCabang.objects.create(wilayah=wilayah, nama="KANTOR DEMO SINTETIS")
        petugas = get_user_model()(username="demo-pratama-petugas", is_active=True)
        petugas.set_unusable_password()
        petugas.save()
        petugas.user_permissions.add(Permission.objects.get(content_type__app_label="faskes", codename="klasifikasi_jenis_faskes"))
        for index, (jenis, label) in enumerate([
            (JenisFaskes.RUMAH_SAKIT, "Rumah Sakit"), (JenisFaskes.KLINIK, "Klinik"),
            (JenisFaskes.PUSKESMAS, "Puskesmas"), (JenisFaskes.BALAI_PENGOBATAN, "Balai Pengobatan"),
            (JenisFaskes.PRAKTIK_DOKTER_BERSAMA, "Praktik Dokter Bersama"),
            (JenisFaskes.BELUM_DIVERIFIKASI, "Klinik bernama demikian, BELUM diverifikasi"),
        ], 1):
            f = Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes=f"DEMO25-{index:02}",
                                      nama_faskes=f"DEMO SINTETIS — {label}")
            if jenis != JenisFaskes.BELUM_DIVERIFIKASI:
                # Use PR24's authorized audited service; never mutate real master records.
                with override_settings(AUTH_WAJIB=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True):
                    klasifikasi.klasifikasikan(faskes_id=f.pk, jenis_baru=jenis,
                        alasan="Fixture sintetis presentasi PR25; bukan klasifikasi faskes nyata.",
                        dasar_verifikasi="Data uji buatan", user=petugas, jenis_diharapkan=f.jenis_faskes,
                        log_diharapkan=0, asal="demo_lokal_pr25")
                f.refresh_from_db()
            if jenis == JenisFaskes.RUMAH_SAKIT:
                for year in range(2000, 2007):
                    buat_kredensial(faskes=f, periode=year, dibuat_oleh=petugas)
        self.stdout.write("DEMO SINTETIS: 6 faskes, 7 histori RS buatan. Bukan dataset Production 4.401/7.")
