"""Laporan READ-ONLY routing formulir dari NAMA faskes: kasus ambigu, konflik dengan klasifikasi resmi, dan sebaran rute.

    python manage.py laporan_routing_nama [--daftar]

Tidak menulis apa pun ke database dan tidak membaca pengaturan routing (hasil sama walau saklar mati), jadi aman dijalankan
sebelum saklar apa pun dinyalakan. Rute dihitung dengan aturan yang sama seperti saat draft dibuat
(`apps.faskes.klasifikasi.routing_dari_nama` untuk jenis BELUM_DIVERIFIKASI). `--daftar` mencetak kode + nama faskes untuk
kasus yang perlu ditinjau (ambigu / konflik) dan kata kunci jenis lain yang TIDAK dipakai routing.
"""

from collections import Counter

from django.core.management.base import BaseCommand

from apps.faskes import klasifikasi, routing_nama
from apps.faskes.models import Faskes, JenisFaskes

# Kata kunci jenis lain yang BUKAN bagian aturan routing: nama seperti ini jatuh ke default RS dan mungkin salah rute.
KATA_TIDAK_DIPAKAI = ("BALAI PENGOBATAN", "PRAKTIK DOKTER", "POLIKLINIK", "KLINIK UTAMA", "KLINIK PRATAMA")


def formulir_penanda(penanda):
    """Formulir yang ditunjuk satu penanda nama (RS -> RS; Klinik/Puskesmas -> Pratama); None bila tidak tunggal."""
    if len(penanda) != 1 or routing_nama.PENANDA_NEGASI in penanda:
        return None
    return klasifikasi.FORMULIR_RS if routing_nama.PENANDA_RS in penanda else klasifikasi.FORMULIR_PRATAMA


class Command(BaseCommand):
    help = "Laporan read-only routing nama faskes: ambigu, konflik dengan klasifikasi resmi, kata kunci tidak dipakai."

    def add_arguments(self, parser):
        parser.add_argument("--daftar", action="store_true", help="Cetak kode dan nama faskes pada kasus yang perlu ditinjau.")

    def handle(self, *args, **opts):
        master = Faskes.objects.master().filter(kantor__isnull=False).order_by("kode_faskes")
        sebaran, ambigu, konflik, tidak_dipakai = Counter(), [], [], []
        for f in master:
            penanda = routing_nama.deteksi_penanda(f.nama_faskes)
            if f.jenis_faskes != JenisFaskes.BELUM_DIVERIFIKASI:
                resmi = klasifikasi.formulir_untuk(f.jenis_faskes)
                sebaran[f"resmi -> {resmi or 'tanpa formulir'}"] += 1
                if penanda and (len(penanda) > 1 or (resmi and formulir_penanda(penanda) != resmi)):
                    konflik.append((f, penanda))
                continue
            r = klasifikasi.routing_dari_nama(f, pratama_tersedia=True)
            if r.ambigu:
                sebaran["belum diverifikasi -> AMBIGU (ditolak, perlu ditinjau)"] += 1
                ambigu.append((f, penanda))
            elif r.alasan:
                sebaran["belum diverifikasi -> ditolak (cakupan lama bukan RS)"] += 1
            else:
                sebaran[f"belum diverifikasi -> {r.formulir} ({r.dasar})"] += 1
            nama = " ".join(routing_nama.kata_nama(f.nama_faskes))
            if r.formulir == klasifikasi.FORMULIR_RS and any(k in nama for k in KATA_TIDAK_DIPAKAI):
                tidak_dipakai.append(f)

        self.stdout.write(f"Faskes master aktif: {master.count()}")
        for kunci in sorted(sebaran):
            self.stdout.write(f"  {kunci}: {sebaran[kunci]}")
        self.stdout.write(f"Kasus ambigu (nama bertentangan, jenis belum diverifikasi): {len(ambigu)}")
        self.stdout.write(f"Konflik nama vs klasifikasi resmi (klasifikasi resmi dipakai): {len(konflik)}")
        self.stdout.write(f"Dirutekan RS tetapi memuat kata kunci jenis lain yang tidak dipakai routing: {len(tidak_dipakai)}")
        if opts["daftar"]:
            for judul, baris in (("AMBIGU", ambigu), ("KONFLIK", konflik)):
                for f, penanda in baris:
                    self.stdout.write(f"  [{judul}] {f.kode_faskes}\t{f.nama_faskes}\t{','.join(sorted(penanda))}\tjenis={f.jenis_faskes}")
            for f in tidak_dipakai:
                self.stdout.write(f"  [KATA-KUNCI-LAIN] {f.kode_faskes}\t{f.nama_faskes}")
