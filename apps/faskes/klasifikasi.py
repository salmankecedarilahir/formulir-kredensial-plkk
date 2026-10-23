"""Klasifikasi jenis faskes dan pemetaannya ke formulir kredensial (fondasi multi-form).

    jenis faskes        RUMAH_SAKIT -> formulir RS (existing)
                        KLINIK, PUSKESMAS, BALAI_PENGOBATAN, PRAKTIK_DOKTER_BERSAMA -> satu formulir PRATAMA
                        LAINNYA -> belum ada formulir
                        BELUM_DIVERIFIKASI -> perlu diklasifikasikan petugas berwenang lebih dulu

Saklar `KLASIFIKASI_FASKES_AKTIF` (default mati): saat mati, aturan lama (cakupan rumah sakit,
`apps.faskes.models.scope_eligible`) dipakai apa adanya, termasuk pesannya.

Otorisasi PERUBAHAN klasifikasi (default DENY), diperiksa di server setiap GET/POST halaman klasifikasi dan sekali
lagi di dalam transaksi `klasifikasikan`:
    saklar hidup  DAN  AUTH_WAJIB=True  DAN  request.user login + aktif  DAN  izin `faskes.klasifikasi_jenis_faskes`.
Mode demo tanpa login (AUTH_WAJIB=False) tidak pernah boleh mengubah klasifikasi: aktor sistem `system-demo` bukan
petugas. Identitas petugas di log selalu `request.user`, tidak pernah dari isian form.

Klasifikasi ikut menyelaraskan `scope_rumah_sakit` (RUMAH_SAKIT -> RUMAH_SAKIT, jenis pasti lainnya ->
NON_RUMAH_SAKIT) agar faskes yang sudah diverifikasi bukan rumah sakit tidak dapat dipakai formulir RS lewat alur lama
bila saklar dimatikan kembali. Perubahan scope ikut tercatat di log yang sama.
"""

from django.conf import settings
from django.db import transaction

from apps.accounts.aktor import USERNAME_AKTOR_SISTEM

from .models import JENIS_BUKAN_RS, Faskes, JenisFaskes, LogKlasifikasiFaskes, ScopeRumahSakit, scope_eligible

IZIN_KLASIFIKASI = "faskes.klasifikasi_jenis_faskes"

FORMULIR_RS = "RS"
FORMULIR_PRATAMA = "PRATAMA"
LABEL_FORMULIR = {
    FORMULIR_RS: "Formulir Kredensial PLKK Rumah Sakit",
    FORMULIR_PRATAMA: "Formulir Kredensial PLKK Pratama",
}
FORMULIR_PER_JENIS = {
    JenisFaskes.RUMAH_SAKIT: FORMULIR_RS,
    JenisFaskes.KLINIK: FORMULIR_PRATAMA,
    JenisFaskes.PUSKESMAS: FORMULIR_PRATAMA,
    JenisFaskes.BALAI_PENGOBATAN: FORMULIR_PRATAMA,
    JenisFaskes.PRAKTIK_DOKTER_BERSAMA: FORMULIR_PRATAMA,
}
# Formulir dasar yang tersedia. Pratama membutuhkan saklar tambahan FORMULIR_PRATAMA_AKTIF (default OFF).
FORMULIR_TERSEDIA = frozenset({FORMULIR_RS})

# Pilihan klasifikasi oleh petugas: semua jenis pasti (bukan "Belum diverifikasi").
JENIS_PILIHAN = tuple((nilai, label) for nilai, label in JenisFaskes.choices if nilai != JenisFaskes.BELUM_DIVERIFIKASI)

ALASAN_MAKS = 1000
ASAL_BUAT_KREDENSIAL = "buat_kredensial"

PESAN_BUKAN_RS = (
    "{nama} ({kode}) ditandai bukan rumah sakit sehingga tidak dapat dipakai untuk Kredensial PLKK Rumah Sakit."
)
PESAN_JENIS_BUKAN_RS = (
    "{nama} ({kode}) telah diklasifikasikan sebagai {jenis}, bukan rumah sakit, "
    "sehingga tidak dapat dipakai untuk Kredensial PLKK Rumah Sakit."
)
PESAN_BELUM_DIVERIFIKASI = (
    "Jenis faskes {nama} ({kode}) belum diverifikasi. Klasifikasi oleh petugas berwenang diperlukan "
    "sebelum kredensial dapat dibuat."
)
PESAN_FORMULIR_BELUM_TERSEDIA = (
    "{nama} ({kode}) berjenis {jenis} dan memakai {formulir}, yang belum tersedia. Kredensial belum dapat dibuat."
)
PESAN_TANPA_FORMULIR = "Belum ada formulir kredensial untuk jenis faskes {jenis} ({nama}, {kode})."


class KlasifikasiError(Exception):
    """Klasifikasi tidak dapat disimpan (pesan aman untuk ditampilkan ke petugas)."""


class KlasifikasiDitolak(KlasifikasiError):
    """Pengguna tidak berwenang, atau fitur tidak aktif."""


class KlasifikasiKedaluwarsa(KlasifikasiError):
    """Klasifikasi faskes sudah diubah orang lain sejak halaman dibuka (form basi)."""


class KlasifikasiTidakValid(KlasifikasiError):
    """Isian tidak sah (jenis di luar pilihan, sama dengan jenis saat ini, alasan kosong/terlalu panjang)."""


def fitur_aktif():
    """Saklar fitur (tampilan jenis faskes + aturan pembuatan kredensial berdasarkan jenis)."""
    return bool(settings.KLASIFIKASI_FASKES_AKTIF)


def perubahan_aktif():
    """Perubahan klasifikasi hanya mungkin bila saklar hidup DAN login wajib aktif (ada autentikasi sungguhan)."""
    return fitur_aktif() and bool(settings.AUTH_WAJIB)


def boleh_mengklasifikasi(user):
    """Pengguna ini boleh mengubah klasifikasi jenis faskes. Default: tidak (deny)."""
    if not perubahan_aktif() or user is None:
        return False
    return bool(
        user.is_authenticated
        and user.is_active
        and user.get_username() != USERNAME_AKTOR_SISTEM
        and user.has_perm(IZIN_KLASIFIKASI)
    )


def formulir_untuk(jenis):
    """Kode formulir untuk jenis faskes, atau None bila jenis belum diverifikasi / belum punya formulir."""
    return FORMULIR_PER_JENIS.get(jenis)


def alasan_tidak_bisa_dibuat(faskes):
    """Alasan (teks) faskes ini belum dapat dipakai membuat kredensial, atau None bila boleh.

    Saat saklar klasifikasi mati, jenis yang sudah ditetapkan non-RS selalu ditolak oleh alur RS, apa pun
    `scope_rumah_sakit`-nya. Saat kedua saklar hidup, empat jenis Pratama memakai formulir Pratama tersendiri.
    Saklar mati: selain itu aturan lama cakupan rumah sakit, pesan sama persis dengan sebelumnya (jenis RUMAH_SAKIT
    dan BELUM_DIVERIFIKASI mengikuti `scope_eligible`).
    Saklar hidup: berdasarkan jenis faskes terverifikasi; belum diverifikasi TIDAK PERNAH dianggap rumah sakit.
    """
    data = {"nama": faskes.nama_faskes, "kode": faskes.kode_faskes}
    jenis = faskes.jenis_faskes
    if not fitur_aktif():
        if jenis in JENIS_BUKAN_RS:
            return PESAN_JENIS_BUKAN_RS.format(jenis=JenisFaskes(jenis).label.lower(), **data)
        return None if scope_eligible(faskes.scope_rumah_sakit) else PESAN_BUKAN_RS.format(**data)
    if jenis == JenisFaskes.BELUM_DIVERIFIKASI:
        return PESAN_BELUM_DIVERIFIKASI.format(**data)
    label_jenis = JenisFaskes(jenis).label.lower()
    formulir = formulir_untuk(jenis)
    if formulir is None:
        return PESAN_TANPA_FORMULIR.format(jenis=label_jenis, **data)
    pratama_tersedia = formulir == FORMULIR_PRATAMA and settings.FORMULIR_PRATAMA_AKTIF
    if formulir not in FORMULIR_TERSEDIA and not pratama_tersedia:
        return PESAN_FORMULIR_BELUM_TERSEDIA.format(jenis=label_jenis, formulir=LABEL_FORMULIR[formulir], **data)
    return None


def info_jenis(faskes):
    """Ringkasan jenis faskes untuk tampilan (API dropdown / halaman). Membaca saja."""
    formulir = formulir_untuk(faskes.jenis_faskes)
    alasan = alasan_tidak_bisa_dibuat(faskes)
    return {
        "jenis": faskes.jenis_faskes,
        "jenis_label": faskes.get_jenis_faskes_display(),
        "terverifikasi": faskes.jenis_faskes != JenisFaskes.BELUM_DIVERIFIKASI,
        "formulir": formulir or "",
        "formulir_label": LABEL_FORMULIR.get(formulir, ""),
        "bisa_dibuat": alasan is None,
        "keterangan": alasan or "",
    }


def log_terakhir_id(faskes):
    """Id log klasifikasi terakhir faskes (0 bila belum pernah). Dipakai sebagai penanda versi form."""
    return faskes.log_klasifikasi.order_by("-pk").values_list("pk", flat=True).first() or 0


def scope_untuk(jenis):
    return ScopeRumahSakit.RUMAH_SAKIT if jenis == JenisFaskes.RUMAH_SAKIT else ScopeRumahSakit.NON_RUMAH_SAKIT


@transaction.atomic
def klasifikasikan(*, faskes_id, jenis_baru, alasan, dasar_verifikasi="", user, jenis_diharapkan, log_diharapkan, asal):
    """Tetapkan jenis faskes + catat log, atomik.

    - Otorisasi diperiksa ulang di sini (bukan hanya di view).
    - Baris faskes dikunci (SELECT ... FOR UPDATE) sehingga dua petugas yang menyimpan bersamaan diproses berurutan;
      yang kedua ditolak sebagai form basi karena `jenis_diharapkan`/`log_diharapkan` tidak lagi cocok.
    - Hanya `jenis_faskes`, `scope_rumah_sakit`, dan `updated_at` yang ditulis. Kredensial yang sudah ada tidak disentuh.
    """
    if not boleh_mengklasifikasi(user):
        raise KlasifikasiDitolak("Anda tidak berwenang mengubah klasifikasi jenis faskes.")
    if jenis_baru not in JenisFaskes.values or jenis_baru == JenisFaskes.BELUM_DIVERIFIKASI:
        raise KlasifikasiTidakValid("Pilih jenis faskes yang tersedia.")
    alasan = (alasan or "").strip()
    dasar_verifikasi = (dasar_verifikasi or "").strip()
    if not alasan:
        raise KlasifikasiTidakValid("Alasan perubahan wajib diisi.")
    if len(alasan) > ALASAN_MAKS:
        raise KlasifikasiTidakValid(f"Alasan perubahan maksimal {ALASAN_MAKS} karakter.")
    if len(dasar_verifikasi) > LogKlasifikasiFaskes._meta.get_field("dasar_verifikasi").max_length:
        raise KlasifikasiTidakValid("Sumber/dasar verifikasi terlalu panjang.")

    faskes = Faskes.objects.select_for_update().get(pk=faskes_id)
    if faskes.jenis_faskes != jenis_diharapkan or log_terakhir_id(faskes) != log_diharapkan:
        raise KlasifikasiKedaluwarsa(
            "Klasifikasi faskes ini sudah diubah petugas lain sejak halaman dibuka. Muat ulang halaman lalu periksa kembali."
        )
    if faskes.jenis_faskes == jenis_baru:
        raise KlasifikasiTidakValid("Jenis faskes yang dipilih sama dengan jenis saat ini.")

    jenis_lama, scope_lama = faskes.jenis_faskes, faskes.scope_rumah_sakit
    faskes.jenis_faskes = jenis_baru
    faskes.scope_rumah_sakit = scope_untuk(jenis_baru)
    faskes.save(update_fields=["jenis_faskes", "scope_rumah_sakit", "updated_at"])
    return LogKlasifikasiFaskes.objects.create(
        faskes=faskes,
        kode_faskes=faskes.kode_faskes,
        nama_faskes=faskes.nama_faskes,
        jenis_sebelum=jenis_lama,
        jenis_sesudah=jenis_baru,
        scope_sebelum=scope_lama,
        scope_sesudah=faskes.scope_rumah_sakit,
        alasan=alasan,
        dasar_verifikasi=dasar_verifikasi,
        aktor=user,
        aktor_username=user.get_username(),
        aktor_email=getattr(user, "email", "") or "",
        asal=asal,
    )
