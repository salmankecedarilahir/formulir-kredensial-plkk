"""Laporan risiko akun (read-only secara bawaan) untuk audit keamanan; opsional menonaktifkan akun atas perintah pemilik.

    manage.py periksa_akun                      # laporan saja, tidak mengubah apa pun
    manage.py periksa_akun --nonaktifkan <username> --konfirmasi   # is_active=False (dapat dibalik); sandi TIDAK diubah

Laporan menandai: superuser/staff dengan sandi yang dapat dipakai (akun berhak tinggi yang tidak diperlukan karena /admin/ tidak
dipasang), akun dengan izin Monitoring, dan akun yang tidak login > 30 hari. Tidak pernah mencetak hash/sandi.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


class Command(BaseCommand):
    help = "Laporan risiko akun (read-only) / nonaktifkan akun tertentu atas perintah pemilik."

    def add_arguments(self, parser):
        parser.add_argument("--nonaktifkan", metavar="USERNAME")
        parser.add_argument("--konfirmasi", action="store_true")

    def handle(self, *args, **o):
        User = get_user_model()
        if o["nonaktifkan"]:
            if not o["konfirmasi"]:
                raise CommandError("Tambahkan --konfirmasi untuk menonaktifkan akun.")
            n = User.objects.filter(**{User.USERNAME_FIELD: o["nonaktifkan"]}).update(is_active=False)
            if not n:
                raise CommandError("Akun tidak ditemukan.")
            self.stdout.write(self.style.SUCCESS("Akun dinonaktifkan (sandi tidak diubah; aktifkan kembali lewat is_active)."))
            return
        batas = timezone.now() - timedelta(days=30)
        risiko = 0
        for u in User.objects.order_by("pk"):
            tanda = []
            izin = sorted(f"{p.content_type.app_label}.{p.codename}" for p in u.user_permissions.select_related("content_type"))
            if u.is_superuser and u.has_usable_password() and u.is_active:
                tanda.append("SUPERUSER-SANDI-AKTIF")
            elif u.is_staff and u.has_usable_password() and u.is_active:
                tanda.append("STAFF-SANDI-AKTIF")
            if any(i.startswith("monitoring.") for i in izin):
                tanda.append("ADMIN-MONITORING")
            if u.is_active and u.has_usable_password() and (u.last_login is None or u.last_login < batas):
                tanda.append("TIDAK-LOGIN-30-HARI")
            risiko += any(t.endswith("SANDI-AKTIF") or t.startswith("TIDAK-LOGIN") for t in tanda)
            self.stdout.write(f"{u.get_username()}\taktif={u.is_active}\tstaff={u.is_staff}\tsuperuser={u.is_superuser}\t"
                              f"izin={','.join(izin) or '-'}\t{' '.join(tanda) or 'OK'}")
        self.stdout.write(f"Akun berisiko: {risiko}")
