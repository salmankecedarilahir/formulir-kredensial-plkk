"""Pemberian / pencabutan izin klasifikasi jenis faskes (`faskes.klasifikasi_jenis_faskes`) kepada petugas.

/admin tidak dipasang, jadi ini satu-satunya jalur aplikasi untuk mengubah izin tersebut; dipakai oleh
`manage.py kelola_izin_klasifikasi` (default dry-run). Aturan:

- Command TIDAK pernah membuat akun dan tidak menerima email sebagai bukti otorisasi. Petugas harus SUDAH memiliki akun
  yang dibuat lewat Login Google (OIDC) aplikasi: di sana server memeriksa `email_verified`, domain persis, dan klaim
  Workspace `hd` (apps.accounts.oauth). Tanda akun seperti itu: username = email (huruf kecil), domain = AUTH_DOMAIN_DIIZINKAN,
  tanpa password yang dapat dipakai, aktif, dan sudah pernah login (last_login terisi).
- Izin hanya diberikan per akun (tidak pernah massal) dan dicatat append-only di LogIzinKlasifikasi bersama alasan,
  referensi persetujuan, dan operator. Pencabutan selalu boleh (mengurangi hak) dan juga dicatat.
- Pemberian ke akun yang sudah punya izin / pencabutan dari akun yang tidak punya izin langsung = tidak ada perubahan
  (tidak dicatat).
"""

from dataclasses import dataclass, field

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import transaction

from apps.accounts.aktor import USERNAME_AKTOR_SISTEM
from apps.accounts.oauth import domain_email

from . import klasifikasi
from .models import AksiIzinKlasifikasi, LogIzinKlasifikasi

ALASAN_MAKS = 1000


class IzinError(Exception):
    """Permintaan ditolak; pesan aman untuk ditampilkan ke operator."""


@dataclass
class Hasil:
    aksi: str
    username: str
    berubah: bool
    diterapkan: bool
    pesan: str
    peringatan: list = field(default_factory=list)
    log: LogIzinKlasifikasi | None = None


def izin_klasifikasi():
    return Permission.objects.get(content_type__app_label=klasifikasi.IZIN_APP_LABEL, codename=klasifikasi.IZIN_CODENAME)


def normalisasi_email(email):
    return (email or "").strip().lower()


def alasan_identitas_tidak_terverifikasi(user):
    """Alasan akun ini BELUM terbukti identitas Google terverifikasi, atau None bila memenuhi semua syarat."""
    domain = settings.AUTH_DOMAIN_DIIZINKAN.strip().lower()
    username = user.get_username()
    if username == USERNAME_AKTOR_SISTEM:
        return "Aktor sistem bukan petugas."
    if not user.is_active:
        return "Akun tidak aktif."
    if username != normalisasi_email(username) or normalisasi_email(user.email) != username:
        return "Username akun bukan email login Google (akun tidak dibuat lewat Login Google)."
    if not domain or domain_email(username) != domain:
        return f"Email akun bukan domain @{domain or '(domain belum dikonfigurasi)'}."
    if user.has_usable_password():
        return "Akun memiliki password lokal (bukan akun Login Google)."
    if user.last_login is None:
        return "Akun belum pernah login lewat Login Google; identitas belum terverifikasi."
    return None


def _validasi_isian(alasan, persetujuan, operator):
    alasan, persetujuan, operator = (alasan or "").strip(), (persetujuan or "").strip(), (operator or "").strip()
    if not alasan:
        raise IzinError("Alasan wajib diisi.")
    if len(alasan) > ALASAN_MAKS:
        raise IzinError(f"Alasan maksimal {ALASAN_MAKS} karakter.")
    if not persetujuan:
        raise IzinError("Referensi persetujuan wajib diisi (mis. nomor tiket/memo persetujuan pemilik).")
    if len(persetujuan) > LogIzinKlasifikasi._meta.get_field("persetujuan").max_length:
        raise IzinError("Referensi persetujuan terlalu panjang.")
    if not operator:
        raise IzinError("Nama operator pelaksana wajib diisi.")
    if len(operator) > LogIzinKlasifikasi._meta.get_field("operator").max_length:
        raise IzinError("Nama operator terlalu panjang.")
    return alasan, persetujuan, operator


def _ambil_user(email, *, kunci):
    email = normalisasi_email(email)
    if not email:
        raise IzinError("Email petugas wajib diisi.")
    User = get_user_model()
    qs = User.objects.select_for_update() if kunci else User.objects
    user = qs.filter(**{User.USERNAME_FIELD: email}).first()
    if user is None:
        raise IzinError(
            "Akun tidak ditemukan. Command ini tidak membuat akun: petugas harus masuk sekali lewat Login Google "
            f"@{settings.AUTH_DOMAIN_DIIZINKAN} (AUTH_WAJIB=True) sebelum diberi izin."
        )
    return user


def izin_langsung(user, perm):
    return user.user_permissions.filter(pk=perm.pk).exists()


def izin_lewat_grup(user, perm):
    return perm.group_set.filter(user=user).exists()


def _peringatan_konfigurasi():
    if not settings.AUTH_WAJIB:
        return ["AUTH_WAJIB=False di konfigurasi ini: izin tersimpan tetapi tidak berlaku sampai login wajib aktif."]
    if not settings.KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF:
        return ["KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF mati di konfigurasi ini: izin belum dapat dipakai."]
    return []


@transaction.atomic
def ubah_izin(*, aksi, email, alasan, persetujuan, operator, terapkan):
    """Beri/cabut izin satu akun. `terapkan=False` (dry-run) memeriksa semuanya tanpa menulis apa pun."""
    if aksi not in AksiIzinKlasifikasi.values:
        raise IzinError("Aksi tidak dikenal.")
    alasan, persetujuan, operator = _validasi_isian(alasan, persetujuan, operator)
    user = _ambil_user(email, kunci=terapkan)
    perm = izin_klasifikasi()
    langsung, grup = izin_langsung(user, perm), izin_lewat_grup(user, perm)
    peringatan = _peringatan_konfigurasi()
    username = user.get_username()

    if aksi == AksiIzinKlasifikasi.BERI:
        masalah = alasan_identitas_tidak_terverifikasi(user)
        if masalah:
            raise IzinError(f"Izin tidak diberikan: {masalah}")
        if langsung:
            return Hasil(aksi, username, False, False, "Akun sudah memiliki izin langsung; tidak ada perubahan.", peringatan)
        if grup:
            peringatan.append("Akun juga sudah memiliki izin lewat grup.")
        pesan = "Izin klasifikasi akan diberikan." if not terapkan else "Izin klasifikasi diberikan."
    else:
        if not langsung:
            if grup:
                peringatan.append("Akun masih memiliki izin lewat grup; cabut keanggotaan grup secara terpisah.")
            return Hasil(aksi, username, False, False, "Akun tidak memiliki izin langsung; tidak ada perubahan.", peringatan)
        if grup:
            peringatan.append("Akun masih memiliki izin lewat grup setelah pencabutan ini.")
        pesan = "Izin klasifikasi akan dicabut." if not terapkan else "Izin klasifikasi dicabut."

    if not terapkan:
        return Hasil(aksi, username, True, False, f"DRY-RUN: {pesan} Tidak ada yang ditulis.", peringatan)

    if aksi == AksiIzinKlasifikasi.BERI:
        user.user_permissions.add(perm)
    else:
        user.user_permissions.remove(perm)
    log = LogIzinKlasifikasi.objects.create(
        aksi=aksi,
        petugas=user,
        petugas_username=username,
        petugas_email=user.email or "",
        alasan=alasan,
        persetujuan=persetujuan,
        operator=operator,
    )
    return Hasil(aksi, username, True, True, pesan, peringatan, log)


def pemegang_izin():
    """Akun yang memegang izin klasifikasi secara eksplisit (langsung/grup) + superuser (yang TIDAK otomatis berlaku). Baca saja."""
    perm = izin_klasifikasi()
    User = get_user_model()
    baris = []
    for user in User.objects.filter(user_permissions=perm).union(User.objects.filter(groups__permissions=perm)).order_by("username"):
        via = [nama for nama, ada in (("langsung", izin_langsung(user, perm)), ("grup", izin_lewat_grup(user, perm))) if ada]
        baris.append((user, "+".join(via), alasan_identitas_tidak_terverifikasi(user)))
    superuser = list(User.objects.filter(is_superuser=True).order_by("username"))
    return baris, superuser
