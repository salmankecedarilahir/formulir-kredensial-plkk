"""Beri / cabut / cek izin Hapus Draft (soft delete) + Pulihkan di dashboard monitoring untuk SATU akun monitoring.

Contoh (dari folder proyek, dengan DATABASE_URL tujuan terpasang di proses itu):

  python manage.py izin_kelola_draft_monitoring --cek                 # status akun plkkmonitor (tanpa mengubah apa pun)
  python manage.py izin_kelola_draft_monitoring --beri                # beri izin monitoring.kelola_draft
  python manage.py izin_kelola_draft_monitoring --cabut               # cabut izin itu
  python manage.py izin_kelola_draft_monitoring --beri --username nama-akun-lain

Aturan:
- Hanya akun yang SUDAH ada, aktif, BUKAN staff/superuser, dan sudah punya izin eksplisit `monitoring.akses_monitoring`.
- Hanya menambah/menghapus satu izin `monitoring.kelola_draft`. Sandi, status aktif, grup, dan izin lain tidak diubah.
- Tidak mencetak sandi atau data lain selain status izin.
"""

from django.apps import apps as registri_app
from django.contrib.auth import get_user_model
from django.contrib.auth.management import create_permissions
from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.monitoring.akses import APP_LABEL, KODE_IZIN
from apps.monitoring.draft import KODE_IZIN_KELOLA

from .siapkan_akun_monitoring import USERNAME_BAWAAN


class Command(BaseCommand):
    help = "Beri/cabut/cek izin monitoring.kelola_draft (Hapus Draft + Pulihkan) untuk satu akun monitoring."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=USERNAME_BAWAAN)
        aksi = parser.add_mutually_exclusive_group(required=True)
        aksi.add_argument("--beri", action="store_true")
        aksi.add_argument("--cabut", action="store_true")
        aksi.add_argument("--cek", action="store_true")

    def handle(self, *args, **opsi):
        User = get_user_model()
        username = (opsi["username"] or "").strip()
        user = User.objects.filter(**{User.USERNAME_FIELD: username}).first()
        if user is None:
            raise CommandError(f"Akun '{username}' tidak ada.")
        izin = self._izin()
        if opsi["cek"]:
            return self._laporkan(user, izin)
        if user.is_staff or user.is_superuser:
            raise CommandError("Akun ini staff/superuser; izin hanya diberikan ke akun monitoring khusus.")
        if opsi["beri"]:
            if not user.is_active:
                raise CommandError("Akun nonaktif; aktifkan lewat siapkan_akun_monitoring --reset-sandi bila memang diperlukan.")
            if not user.user_permissions.filter(content_type__app_label=APP_LABEL, codename=KODE_IZIN).exists():
                raise CommandError("Akun belum punya izin monitoring.akses_monitoring; izin kelola draft tidak diberikan.")
            with transaction.atomic():
                user.user_permissions.add(izin)
            self.stdout.write(f"Izin {APP_LABEL}.{KODE_IZIN_KELOLA} diberikan ke '{username}'.")
        else:
            with transaction.atomic():
                user.user_permissions.remove(izin)
            self.stdout.write(f"Izin {APP_LABEL}.{KODE_IZIN_KELOLA} dicabut dari '{username}'.")
        user = User.objects.get(pk=user.pk)
        self._laporkan(user, izin)

    def _laporkan(self, user, izin):
        langsung = user.user_permissions.filter(pk=izin.pk).exists()
        lewat_grup = Permission.objects.filter(pk=izin.pk, group__user=user).exists()
        akses = user.user_permissions.filter(content_type__app_label=APP_LABEL, codename=KODE_IZIN).exists()
        self.stdout.write(
            f"Akun '{user.get_username()}': aktif={user.is_active} | staff={user.is_staff} | superuser={user.is_superuser} | "
            f"izin monitoring={akses} | izin kelola draft langsung={langsung} | lewat grup={lewat_grup}"
        )

    @staticmethod
    def _izin():
        """Izin kelola draft; dibuat bila post_migrate belum sempat berjalan (aman diulang)."""
        create_permissions(registri_app.get_app_config(APP_LABEL), verbosity=0, interactive=False)
        try:
            return Permission.objects.get(content_type__app_label=APP_LABEL, codename=KODE_IZIN_KELOLA)
        except Permission.DoesNotExist:
            raise CommandError("Izin monitoring.kelola_draft belum ada: jalankan migrasi monitoring terlebih dahulu.") from None
