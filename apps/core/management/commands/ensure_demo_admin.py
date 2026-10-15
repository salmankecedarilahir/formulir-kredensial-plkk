"""Buat/perbarui akun Django admin INTERNAL (/admin/) secara IDEMPOTEN dari environment (tanpa password bawaan).

Aplikasi utama tidak memakai login; akun ini hanya untuk Django admin (opsional, tidak ditautkan di UI).
Aktor audit aplikasi adalah user internal `system-demo` (apps/accounts/aktor.py), bukan akun ini.

    DEMO_ADMIN_USERNAME=... DEMO_ADMIN_PASSWORD=... python manage.py ensure_demo_admin

- Kedua variabel wajib; tidak ada nilai default. Bila hilang: gagal dengan pesan jelas.
- Menjalankan berulang tidak membuat user ganda: user dibuat bila belum ada; password hanya diubah bila berbeda;
  is_staff/is_superuser/is_active dipastikan True (syarat login Django admin).
- Password divalidasi dengan AUTH_PASSWORD_VALIDATORS dan TIDAK PERNAH dicetak atau dicatat ke log.
- Dijalankan dari mesin lokal terhadap database deployment (lihat docs/DEPLOY-VERCEL.md); jangan simpan password di repo.
"""

import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Buat atau perbarui admin demo dari DEMO_ADMIN_USERNAME / DEMO_ADMIN_PASSWORD (idempotent)."

    def handle(self, *args, **options):
        username = (os.environ.get("DEMO_ADMIN_USERNAME") or "").strip()
        password = os.environ.get("DEMO_ADMIN_PASSWORD") or ""
        if not username or not password:
            raise CommandError(
                "DEMO_ADMIN_USERNAME dan DEMO_ADMIN_PASSWORD wajib diisi di environment (tidak ada nilai bawaan)."
            )

        User = get_user_model()
        with transaction.atomic():
            user = User.objects.filter(**{User.USERNAME_FIELD: username}).first()
            dibuat = user is None
            if dibuat:
                user = User(**{User.USERNAME_FIELD: username})
            if dibuat or not user.check_password(password):
                try:
                    validate_password(password, user)
                except ValidationError as exc:
                    raise CommandError("Password admin demo ditolak: " + " ".join(exc.messages)) from None
            berubah = dibuat
            if dibuat or not user.check_password(password):
                user.set_password(password)
                berubah = True
            for nama in ("is_staff", "is_superuser", "is_active"):
                if not getattr(user, nama):
                    setattr(user, nama, True)
                    berubah = True
            if berubah:
                user.save()

        if dibuat:
            self.stdout.write(self.style.SUCCESS(f"Admin demo '{username}' dibuat."))
        elif berubah:
            self.stdout.write(self.style.SUCCESS(f"Admin demo '{username}' diperbarui."))
        else:
            self.stdout.write(f"Admin demo '{username}' sudah sesuai; tidak ada perubahan.")
