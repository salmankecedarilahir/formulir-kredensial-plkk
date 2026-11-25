"""Laporan jejak audit autentikasi administrator (LogAutentikasi), read-only. Untuk investigasi insiden oleh tim IT Security.

    manage.py laporan_autentikasi [--hari 7] [--akun plkkmonitor] [--kejadian MASUK_GAGAL]

Kolom: waktu (WIB), kejadian, pintu, akun, sidik klien (12 hex HMAC IP), sidik User-Agent, sidik sesi. Tidak ada IP mentah/sandi.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.monitoring.models import LogAutentikasi


class Command(BaseCommand):
    help = "Tampilkan jejak audit autentikasi administrator (read-only)."

    def add_arguments(self, parser):
        parser.add_argument("--hari", type=int, default=7)
        parser.add_argument("--akun")
        parser.add_argument("--kejadian", choices=[k for k, _ in LogAutentikasi.PILIHAN_KEJADIAN])

    def handle(self, *args, **o):
        qs = LogAutentikasi.objects.filter(waktu__gte=timezone.now() - timedelta(days=max(1, o["hari"]))).order_by("waktu")
        if o["akun"]:
            qs = qs.filter(akun_username=o["akun"])
        if o["kejadian"]:
            qs = qs.filter(kejadian=o["kejadian"])
        n = 0
        for r in qs.iterator():
            n += 1
            self.stdout.write(f"{timezone.localtime(r.waktu):%Y-%m-%d %H:%M:%S}\t{r.kejadian}\t{r.pintu}\t{r.akun_username or '-'}\t"
                              f"{r.klien[:12]}\t{r.agen}\t{r.sesi or '-'}")
        self.stdout.write(f"Total: {n}")
