"""Siapkan akun khusus dashboard monitoring tanpa pernah mencetak sandi.

Contoh (PowerShell, dari folder proyek, dengan DATABASE_URL tujuan sudah terpasang di proses itu):

  # akun baru, sandi acak ditulis ke berkas di LUAR repo (izin 0600 di Linux; di Windows letakkan di folder berhak akses terbatas)
  python manage.py siapkan_akun_monitoring --berkas-sandi C:\\Rahasia\\sandi-monitoring.txt

  # sandi dari variabel lingkungan yang Anda siapkan sendiri (nilainya tidak dicetak)
  python manage.py siapkan_akun_monitoring --sandi-dari-env SANDI_MONITORING_BARU --reset-sandi

  python manage.py siapkan_akun_monitoring --cek            # status akun (tanpa sandi)
  python manage.py siapkan_akun_monitoring --nonaktifkan    # menutup akses

Aturan:
- Username bawaan `plkkmonitor`. Akun dibuat aktif, BUKAN staff, BUKAN superuser, dan diberi izin `monitoring.akses_monitoring`.
- Sandi acak = secrets.token_urlsafe(24) (192 bit). Disimpan hanya sebagai hash standar Django (PBKDF2). Sandi tidak ditulis ke
  stdout/stderr/log/riwayat shell; satu-satunya jejaknya adalah berkas yang Anda tentukan sendiri. HAPUS berkas itu setelah sandi
  disimpan di pengelola sandi.
- Akun yang sudah ada tidak diubah sandinya kecuali `--reset-sandi` (yang juga mengaktifkan kembali dan mengakhiri semua sesi lama,
  karena hash sandi berubah). Akun staff/superuser tidak pernah dipakai ulang sebagai akun monitoring.
- Berkas sandi tidak boleh berada di dalam folder proyek (mencegah ikut ter-commit).
- Sandi yang Anda suplai lewat --sandi-dari-env minimal 16 karakter, lolos validator proyek, dan juga ditolak bila memuat username
  atau kata tebakan umum, hanya memakai satu-dua jenis karakter (kecuali frasa >= 24 karakter), atau punya < 8 karakter berbeda.
"""

import os
import secrets
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.management import create_permissions
from django.contrib.auth.models import Permission
from django.contrib.auth.password_validation import validate_password
from django.apps import apps as registri_app
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.aktor import USERNAME_AKTOR_SISTEM
from apps.monitoring.akses import APP_LABEL, KODE_IZIN

USERNAME_BAWAAN = "plkkmonitor"
PANJANG_MINIMAL_SANDI = 16

# Aturan tambahan HANYA untuk sandi yang disuplai operator lewat --sandi-dari-env (sandi acak token_urlsafe(24) sudah 192 bit).
# Validator bawaan Django tidak menolak sandi seperti "password12345678"; aturan ini menutup celah itu tanpa mencetak sandinya.
KARAKTER_BERBEDA_MINIMAL = 8
PANJANG_FRASA_SANDI = 24  # frasa sandi sepanjang ini boleh hanya huruf kecil + spasi
KATA_TEBAKAN_UMUM = ("password", "passwd", "sandi", "qwerty", "123456", "abcdef", "letmein", "admin", "plkk", "bpjs", "monitor")


class Command(BaseCommand):
    help = "Buat/atur akun khusus dashboard monitoring tanpa mencetak sandi (lihat docstring modul)."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=USERNAME_BAWAAN)
        sumber = parser.add_mutually_exclusive_group()
        sumber.add_argument("--berkas-sandi", metavar="PATH", help="Tulis sandi ACAK ke berkas baru ini (harus belum ada, di luar folder proyek).")
        sumber.add_argument("--sandi-dari-env", metavar="NAMA_VARIABEL", help="Pakai sandi dari variabel lingkungan ini (tidak dicetak).")
        parser.add_argument("--reset-sandi", action="store_true", help="Ganti sandi akun yang sudah ada (juga mengaktifkan kembali).")
        parser.add_argument("--nonaktifkan", action="store_true", help="Nonaktifkan akun (akses ditutup).")
        parser.add_argument("--cek", action="store_true", help="Tampilkan status akun saja, tanpa mengubah apa pun.")

    # ------------------------------------------------------------------------------------------------
    def handle(self, *args, **opsi):
        User = get_user_model()
        username = (opsi["username"] or "").strip()
        self._validasi_username(User, username)
        user = User.objects.filter(**{User.USERNAME_FIELD: username}).first()

        if opsi["cek"]:
            return self._cek(user, username)
        if opsi["nonaktifkan"]:
            return self._nonaktifkan(user, username)
        return self._siapkan(User, user, username, opsi)

    # ------------------------------------------------------------------------------------------------
    @staticmethod
    def _validasi_username(User, username):
        if username == USERNAME_AKTOR_SISTEM:
            raise CommandError("Username ini dicadangkan untuk aktor sistem aplikasi.")
        try:
            User._meta.get_field(User.USERNAME_FIELD).run_validators(username)
        except ValidationError as exc:
            raise CommandError(f"Username tidak valid: {' '.join(exc.messages)}") from None
        if len(username) < 3:
            raise CommandError("Username minimal 3 karakter.")

    def _cek(self, user, username):
        if user is None:
            self.stdout.write(f"Akun '{username}': belum ada.")
            return
        izin = self._punya_izin_eksplisit(user)
        self.stdout.write(
            f"Akun '{username}': ada | aktif={user.is_active} | staff={user.is_staff} | superuser={user.is_superuser} | "
            f"izin monitoring eksplisit={izin} | sandi dapat dipakai={user.has_usable_password()}"
        )

    def _nonaktifkan(self, user, username):
        if user is None:
            raise CommandError(f"Akun '{username}' tidak ada.")
        user.is_active = False
        user.save(update_fields=["is_active"])
        self.stdout.write(f"Akun '{username}' dinonaktifkan. Sesi yang masih terbuka tidak berlaku lagi.")

    def _siapkan(self, User, user, username, opsi):
        baru = user is None
        reset = opsi["reset_sandi"]
        if not baru and (user.is_staff or user.is_superuser):
            raise CommandError("Akun ini staff/superuser; akun monitoring harus akun khusus. Pilih --username lain.")
        butuh_sandi = baru or reset
        if reset and baru:
            raise CommandError("--reset-sandi hanya untuk akun yang sudah ada.")
        if butuh_sandi and not (opsi["berkas_sandi"] or opsi["sandi_dari_env"]):
            raise CommandError("Tentukan sumber sandi: --berkas-sandi PATH (sandi acak) atau --sandi-dari-env NAMA_VARIABEL.")
        if not butuh_sandi and (opsi["berkas_sandi"] or opsi["sandi_dari_env"]):
            raise CommandError("Akun sudah ada; sandi tidak diubah tanpa --reset-sandi.")

        berkas = None
        sandi = None
        if butuh_sandi:
            if opsi["berkas_sandi"]:
                berkas = self._siapkan_jalur_berkas(opsi["berkas_sandi"])
                sandi = secrets.token_urlsafe(24)
            else:
                sandi = os.environ.get(opsi["sandi_dari_env"], "")
                self._validasi_sandi(User, username, sandi)

        try:
            with transaction.atomic():
                if baru:
                    user = User(**{User.USERNAME_FIELD: username}, is_active=True, is_staff=False, is_superuser=False)
                if butuh_sandi:
                    user.set_password(sandi)  # hash standar Django; sandi mentah tidak disimpan
                    user.is_active = True
                user.save()
                user.user_permissions.add(self._izin())
                if berkas is not None:
                    self._tulis_berkas(berkas, sandi)
        except Exception:
            if berkas is not None and berkas.exists():
                berkas.unlink()  # jangan tinggalkan sandi yang tidak pernah berlaku
            raise

        if baru:
            self.stdout.write(f"Akun '{username}' dibuat (aktif, bukan staff, bukan superuser) dengan izin monitoring.")
        elif reset:
            self.stdout.write(f"Sandi akun '{username}' diganti dan akun diaktifkan; semua sesi lama tidak berlaku lagi.")
        else:
            self.stdout.write(f"Akun '{username}' sudah ada; sandi tidak diubah. Izin monitoring dipastikan ada.")
        if berkas is not None:
            self.stdout.write(f"Sandi acak ditulis ke: {berkas}")
            self.stdout.write("Simpan di pengelola sandi, lalu HAPUS berkas itu. Sandi tidak dicetak di mana pun.")
            if os.name != "posix":
                self.stdout.write("Catatan: di Windows izin 0600 tidak berlaku; pastikan folder tujuan hanya dapat dibaca akun Anda.")

    # ------------------------------------------------------------------------------------------------
    @staticmethod
    def _punya_izin_eksplisit(user):
        return user.user_permissions.filter(content_type__app_label=APP_LABEL, codename=KODE_IZIN).exists()

    @staticmethod
    def _izin():
        """Izin monitoring; dibuat bila `migrate` belum sempat menjalankan post_migrate (aman diulang)."""
        create_permissions(registri_app.get_app_config(APP_LABEL), verbosity=0, interactive=False)
        return Permission.objects.get(content_type__app_label=APP_LABEL, codename=KODE_IZIN)

    @staticmethod
    def _validasi_sandi(User, username, sandi):
        if len(sandi) < PANJANG_MINIMAL_SANDI:
            raise CommandError(f"Sandi dari variabel lingkungan kosong atau kurang dari {PANJANG_MINIMAL_SANDI} karakter.")
        try:
            validate_password(sandi, User(**{User.USERNAME_FIELD: username}))
        except ValidationError as exc:
            raise CommandError(f"Sandi ditolak validator: {' '.join(exc.messages)}") from None
        alasan = Command._alasan_mudah_ditebak(sandi, username)
        if alasan:
            raise CommandError(f"Sandi terlalu mudah ditebak: {alasan}.")

    @staticmethod
    def _alasan_mudah_ditebak(sandi, username):
        """Alasan penolakan (tanpa mengutip sandi), atau None bila lolos."""
        rendah = sandi.lower()
        if len(set(sandi)) < KARAKTER_BERBEDA_MINIMAL:
            return f"kurang dari {KARAKTER_BERBEDA_MINIMAL} karakter berbeda"
        if username and username.lower() in rendah:
            return "memuat username"
        if any(kata in rendah for kata in KATA_TEBAKAN_UMUM):
            return "memuat kata atau pola yang umum ditebak"
        kelas = sum(bool(ada) for ada in (
            any(c.islower() for c in sandi), any(c.isupper() for c in sandi),
            any(c.isdigit() for c in sandi), any(not c.isalnum() for c in sandi),
        ))
        if kelas < 3 and len(sandi) < PANJANG_FRASA_SANDI:
            return f"campurkan huruf besar, huruf kecil, angka, dan simbol, atau pakai frasa sandi minimal {PANJANG_FRASA_SANDI} karakter"
        return None

    @staticmethod
    def _siapkan_jalur_berkas(teks):
        jalur = Path(teks)
        if not jalur.is_absolute():
            raise CommandError("--berkas-sandi harus path absolut.")
        jalur = jalur.resolve()
        folder_proyek = Path(settings.BASE_DIR).resolve()
        if jalur == folder_proyek or folder_proyek in jalur.parents:
            raise CommandError("Berkas sandi tidak boleh berada di dalam folder proyek (risiko ikut ter-commit).")
        if jalur.exists():
            raise CommandError("Berkas sandi sudah ada; tidak ditimpa. Pilih nama lain atau hapus berkas lama dulu.")
        if not jalur.parent.is_dir():
            raise CommandError("Folder tujuan berkas sandi belum ada.")
        return jalur

    @staticmethod
    def _tulis_berkas(jalur, sandi):
        # O_EXCL: gagal bila berkas muncul di antara pemeriksaan dan penulisan (tidak pernah menimpa).
        fd = os.open(jalur, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii", newline="") as f:
            f.write(sandi + "\n")
