from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.monitoring.models import EksporMonitoring


class Command(BaseCommand):
    help = "Hapus hanya inventaris ekspor yang sudah kedaluwarsa, tanpa menyentuh audit atau data pengajuan."

    def handle(self, *args, **options):
        sekarang = timezone.now()
        jumlah = 0
        while True:
            with transaction.atomic():
                # Same lock order as download accounting: parent before the inventoried quota row.
                ids = list(EksporMonitoring.objects.select_for_update().filter(berakhir__lte=sekarang)
                           .order_by("berakhir", "pk").values_list("pk", flat=True)[:100])
                if not ids:
                    break
                total, _ = EksporMonitoring.objects.filter(pk__in=ids, berakhir__lte=sekarang).delete()
                jumlah += total
        self.stdout.write(f"Pembersihan selesai: {jumlah} baris inventaris, bagian dan kuota inventaris dihapus; audit dipertahankan.")
