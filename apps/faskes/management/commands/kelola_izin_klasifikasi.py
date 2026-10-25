"""Kelola izin klasifikasi jenis faskes (`faskes.klasifikasi_jenis_faskes`) per petugas. DEFAULT: DRY-RUN.

    python manage.py kelola_izin_klasifikasi daftar
    python manage.py kelola_izin_klasifikasi beri  --email petugas@bpjsketenagakerjaan.go.id --alasan "..." \\
        --persetujuan "MEMO-123" --operator "Nama Operator"                        # dry-run, tidak menulis
    python manage.py kelola_izin_klasifikasi beri  ... --terapkan --konfirmasi-database <NAMA_DATABASE>
    python manage.py kelola_izin_klasifikasi cabut ... [--terapkan --konfirmasi-database <NAMA_DATABASE>]

- Tidak membuat akun, tidak memberi izin massal, tidak menerima email sebagai bukti: akun harus sudah dibuat lewat
  Login Google terverifikasi (lihat apps.faskes.izin).
- Menulis hanya dengan --terapkan DAN --konfirmasi-database yang sama persis dengan nama database koneksi aktif
  (mencegah salah sasaran). Hanya vendor + nama database yang dicetak; host/kredensial tidak pernah dicetak.
- Menjalankan ini terhadap database Production adalah perubahan Production: wajib persetujuan terpisah pemilik dan
  prosedur koneksi yang disetujui (docs/DEPLOY-VERCEL.md). --persetujuan hanya mencatat referensinya.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.faskes import izin
from apps.faskes.models import AksiIzinKlasifikasi


class Command(BaseCommand):
    help = "Beri/cabut/daftar izin klasifikasi jenis faskes per petugas (default dry-run, tercatat di log audit)."

    def add_arguments(self, parser):
        parser.add_argument("aksi", choices=["daftar", "beri", "cabut"])
        parser.add_argument("--email", default="", help="Email Login Google petugas (akun harus sudah ada).")
        parser.add_argument("--alasan", default="", help="Alasan pemberian/pencabutan (wajib untuk beri/cabut).")
        parser.add_argument("--persetujuan", default="", help="Referensi persetujuan pemilik (wajib untuk beri/cabut).")
        parser.add_argument("--operator", default="", help="Nama operator pelaksana (wajib untuk beri/cabut).")
        parser.add_argument("--terapkan", action="store_true", help="Benar-benar menulis. Tanpa ini: dry-run.")
        parser.add_argument("--konfirmasi-database", default="", help="Wajib bersama --terapkan: nama database koneksi aktif.")

    def handle(self, *args, **opts):
        nama_db = str(connection.settings_dict.get("NAME") or "")
        self.stdout.write(f"Database: {connection.vendor} / {nama_db}")
        if opts["aksi"] == "daftar":
            return self._daftar()

        terapkan = opts["terapkan"]
        if terapkan and opts["konfirmasi_database"] != nama_db:
            raise CommandError("--terapkan memerlukan --konfirmasi-database yang sama persis dengan nama database di atas.")
        if not terapkan and opts["konfirmasi_database"]:
            raise CommandError("--konfirmasi-database hanya dipakai bersama --terapkan.")
        aksi = AksiIzinKlasifikasi.BERI if opts["aksi"] == "beri" else AksiIzinKlasifikasi.CABUT
        try:
            hasil = izin.ubah_izin(
                aksi=aksi,
                email=opts["email"],
                alasan=opts["alasan"],
                persetujuan=opts["persetujuan"],
                operator=opts["operator"],
                terapkan=terapkan,
            )
        except izin.IzinError as exc:
            raise CommandError(str(exc)) from None

        for teks in hasil.peringatan:
            self.stdout.write(self.style.WARNING(f"Peringatan: {teks}"))
        gaya = self.style.SUCCESS if hasil.diterapkan else (lambda t: t)
        self.stdout.write(gaya(f"{hasil.username}: {hasil.pesan}"))
        if hasil.log is not None:
            self.stdout.write(f"Log audit izin #{hasil.log.pk} dicatat.")

    def _daftar(self):
        baris, superuser = izin.pemegang_izin()
        self.stdout.write(f"Pemegang izin klasifikasi eksplisit: {len(baris)}")
        for user, via, masalah in baris:
            status = "aktif" if user.is_active else "NONAKTIF"
            self.stdout.write(f"  {user.get_username()}\tvia {via}\t{status}\t{masalah or 'identitas Google terverifikasi'}")
        if superuser:
            self.stdout.write(
                f"Superuser ({len(superuser)}) TIDAK otomatis boleh mengklasifikasi tanpa izin eksplisit: "
                + ", ".join(u.get_username() for u in superuser)
            )
