"""Laporan READ-ONLY klasifikasi faskes: jumlah per jenis, per cakupan rumah sakit, dan bukti verifikasi scope lama.

    python manage.py laporan_klasifikasi_faskes [--kode]

Tidak menulis apa pun ke database. Bukti verifikasi scope lama = entri log admin Django (LogEntry) untuk faskes
tersebut berisi perubahan "Cakupan rumah sakit" (dibuat aksi massal admin). Faskes dengan scope RUMAH_SAKIT tanpa
bukti tidak boleh dianggap terverifikasi. Hanya kode faskes yang dicetak (dengan --kode), tanpa data lain.
"""

from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand
from django.db.models import Count

from apps.faskes.models import Faskes, JenisFaskes, LogKlasifikasiFaskes, ScopeRumahSakit

PENANDA_LOG_SCOPE = "Cakupan rumah sakit"


class Command(BaseCommand):
    help = "Laporan read-only klasifikasi jenis faskes dan bukti verifikasi cakupan rumah sakit lama."

    def add_arguments(self, parser):
        parser.add_argument("--kode", action="store_true", help="Cetak kode faskes scope RUMAH_SAKIT beserta status buktinya.")

    def handle(self, *args, **opts):
        aktif = Faskes.objects.master().filter(kantor__isnull=False)
        self.stdout.write(f"Faskes master aktif: {aktif.count()} (legacy tanpa kantor: {Faskes.objects.filter(kantor__isnull=True).count()})")
        self.stdout.write(f"Entri faskes baru (bukan master, belum diverifikasi): {Faskes.objects.faskes_baru().count()}")

        per_jenis = dict(aktif.values_list("jenis_faskes").annotate(n=Count("pk")).order_by())
        self.stdout.write("Per jenis faskes:")
        for nilai, label in JenisFaskes.choices:
            self.stdout.write(f"  {label}: {per_jenis.get(nilai, 0)}")

        per_scope = dict(aktif.values_list("scope_rumah_sakit").annotate(n=Count("pk")).order_by())
        self.stdout.write("Per cakupan rumah sakit (lama):")
        for nilai, label in ScopeRumahSakit.choices:
            self.stdout.write(f"  {label}: {per_scope.get(nilai, 0)}")

        ct = ContentType.objects.get_for_model(Faskes)
        bukti = set(
            LogEntry.objects.filter(content_type=ct, change_message__contains=PENANDA_LOG_SCOPE).values_list("object_id", flat=True)
        )
        rs = list(Faskes.objects.filter(scope_rumah_sakit=ScopeRumahSakit.RUMAH_SAKIT).order_by("kode_faskes"))
        dengan_bukti = [f for f in rs if str(f.pk) in bukti]
        self.stdout.write(
            f"Scope RUMAH_SAKIT: {len(rs)} faskes; dengan bukti log admin: {len(dengan_bukti)}; tanpa bukti: {len(rs) - len(dengan_bukti)}"
        )
        self.stdout.write(f"Log klasifikasi jenis tercatat: {LogKlasifikasiFaskes.objects.count()}")
        if opts["kode"]:
            for f in rs:
                self.stdout.write(f"  {f.kode_faskes}\t{'ada bukti' if f in dengan_bukti else 'TANPA bukti'}\tjenis={f.jenis_faskes}")
