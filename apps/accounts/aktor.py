"""Aktor untuk jejak audit.

Bila pengguna login (AUTH_WAJIB=True), aktor audit = pengguna yang login (`aktor_untuk(request)`). Bila tidak ada login
(mode demo), aktor = user internal `system-demo` seperti di bawah.

Pada mode demo (AUTH_WAJIB=False) tidak ada autentikasi: siapa pun yang membuka URL dapat memakai seluruh alur.
Kolom audit (dibuat_oleh, diupload_oleh, diverifikasi_oleh, ...) tetap diisi, dengan satu user internal bernama
`system-demo` yang dikelola di sini.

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


def aktor_untuk(request):
    """Aktor audit untuk request ini: pengguna yang login (AUTH_WAJIB=True), atau `system-demo` pada mode demo tanpa login.

    Hanya pengguna aktif yang dihitung; request anonim (mode demo) memakai aktor sistem seperti sebelumnya.
    """
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.is_active:
        return user
    return get_system_actor()


def nama_tampil(user):
    """Nama aktor untuk UI/snapshot: aktor sistem tampil sebagai "Sistem"."""
    if user is None:
        return ""
    username = user.get_username()
    return NAMA_AKTOR_SISTEM if username == USERNAME_AKTOR_SISTEM else username
