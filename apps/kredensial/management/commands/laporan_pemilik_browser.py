"""Laporan BACA-SAJA: berapa kredensial yang kepemilikannya terikat pada cookie browser (`plkk_pemilik`).

Dipakai untuk menilai dampak pindah hostname (cookie bersifat host-only: hostname baru = semua browser kehilangan cookie,
lihat docs/MIGRASI-DATA-VPS.md). Hanya JUMLAH yang dicetak: tidak ada ID kredensial, hash pemilik, nama faskes, atau isi data.
Perintah ini TIDAK mengubah data dan TIDAK membuka akses ke kredensial mana pun.
"""

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count, Q

from apps.kredensial.models import Kredensial, StatusKredensial


class Command(BaseCommand):
    help = "Hitung kredensial menurut status kepemilikan browser (hanya jumlah; tidak mencetak identitas)."

    def handle(self, *args, **opsi):
        agregat = Kredensial.objects.aggregate(
            total=Count("pk"),
            terikat=Count("pk", filter=Q(pemilik_browser__isnull=False)),
            tanpa_pemilik=Count("pk", filter=Q(pemilik_browser__isnull=True)),
            pemilik_berbeda=Count("pemilik_browser", distinct=True),
        )
        self.stdout.write("Saklar: KREDENSIAL_PER_BROWSER_AKTIF=%s, AUTH_WAJIB=%s" % (settings.KREDENSIAL_PER_BROWSER_AKTIF, settings.AUTH_WAJIB))
        self.stdout.write(f"Total kredensial                         : {agregat['total']}")
        self.stdout.write(f"Terikat pada cookie browser              : {agregat['terikat']} (dari {agregat['pemilik_berbeda']} browser berbeda)")
        self.stdout.write(f"Tanpa pemilik (dibuat sebelum fitur ini) : {agregat['tanpa_pemilik']}")
        self.stdout.write("")
        self.stdout.write("Menurut status (terikat / tanpa pemilik):")
        for kode, label in StatusKredensial.choices:
            qs = Kredensial.objects.filter(status=kode)
            self.stdout.write(f"  {label:<32}: {qs.filter(pemilik_browser__isnull=False).count()} / {qs.filter(pemilik_browser__isnull=True).count()}")
        self.stdout.write("")
        self.stdout.write(
            "Dampak pindah hostname: cookie browser tidak ikut pindah, sehingga kredensial 'terikat' di atas tidak dapat "
            "dibuka dari browser mana pun lewat web (data tetap utuh di database). Kredensial 'tanpa pemilik' memang tidak "
            "dapat dibuka siapa pun selama KREDENSIAL_PER_BROWSER_AKTIF hidup."
        )
