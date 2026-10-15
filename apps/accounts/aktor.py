"""Aktor sistem untuk jejak audit.

Aplikasi demo ini TIDAK memiliki autentikasi pengguna: siapa pun yang membuka URL dapat memakai
seluruh alur. Kolom audit (dibuat_oleh, diupload_oleh, diverifikasi_oleh, ...) tetap diisi, tetapi
dengan satu user internal bernama `system-demo` yang dikelola di sini (bukan `request.user`).

- User internal tidak aktif, tanpa password yang dapat dipakai, bukan staff: tidak dapat login
  (baik ke aplikasi maupun ke Django admin).
- Dibuat sekali (idempotent) saat pertama dibutuhkan; tidak pernah dibuat per request.
- UI menampilkan aktor ini sebagai "Sistem" (NAMA_AKTOR_SISTEM), bukan username teknisnya.
"""

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

USERNAME_AKTOR_SISTEM = "system-demo"
NAMA_AKTOR_SISTEM = "Sistem"


def get_system_actor():
    """Kembalikan user internal `system-demo` (dibuat bila belum ada)."""
    User = get_user_model()
    filter_user = {User.USERNAME_FIELD: USERNAME_AKTOR_SISTEM}
    user = User.objects.filter(**filter_user).first()
    if user is not None:
        return user
    try:
        with transaction.atomic():
            user = User(**filter_user, is_active=False, is_staff=False, is_superuser=False)
            user.set_unusable_password()
            user.save()
    except IntegrityError:  # request lain membuatnya lebih dulu
        user = User.objects.get(**filter_user)
    return user


def nama_tampil(user):
    """Nama aktor untuk UI/snapshot: aktor sistem tampil sebagai "Sistem"."""
    if user is None:
        return ""
    username = user.get_username()
    return NAMA_AKTOR_SISTEM if username == USERNAME_AKTOR_SISTEM else username
