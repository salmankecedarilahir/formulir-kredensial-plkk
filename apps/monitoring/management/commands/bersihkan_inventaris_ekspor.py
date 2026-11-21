from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.monitoring.models import EksporMonitoring


class Command(BaseCommand):
    help = "Hapus hanya inventaris ekspor yang sudah kedaluwarsa, tanpa menyentuh audit atau data pengajuan."

    def handle(self, *args, **options):
        sekarang = timezone.now()
        jumlah = 0
        while True:
            ids = list(EksporMonitoring.objects.filter(berakhir__lte=sekarang).order_by("berakhir")
                       .values_list("pk", flat=True)[:100])
            if not ids:
                break
            # Recheck expiry before deleting; a concurrent extension must not be deleted.
            total, _ = EksporMonitoring.objects.filter(pk__in=ids, berakhir__lte=sekarang).delete()
            jumlah += total
        self.stdout.write(f"Pembersihan selesai: {jumlah} baris inventaris dan bagian dihapus; audit dipertahankan.")
