"""Klasifikasi jenis faskes dan pemetaannya ke formulir kredensial (fondasi multi-form).

    jenis faskes        RUMAH_SAKIT -> formulir RS (existing)
                        KLINIK, PUSKESMAS, BALAI_PENGOBATAN, PRAKTIK_DOKTER_BERSAMA -> satu formulir PRATAMA
                        LAINNYA -> belum ada formulir
                        BELUM_DIVERIFIKASI -> perlu diklasifikasikan petugas berwenang lebih dulu

Saklar (semua default mati):
- `KLASIFIKASI_FASKES_AKTIF` = ROUTING. Mati: aturan lama (cakupan rumah sakit, `apps.faskes.models.scope_eligible`)
  dipakai apa adanya, termasuk pesannya. Hidup: jenis terverifikasi menentukan formulir.
- `ROUTING_NAMA_FASKES_AKTIF` = routing bawaan dari NAMA faskes untuk jenis yang BELUM diverifikasi, hanya saat routing
  hidup (lihat `tentukan_routing`). Bukan klasifikasi resmi: `Faskes.jenis_faskes` tidak pernah diubah olehnya.
- `KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF` = PENGELOLAAN (halaman daftar + halaman klasifikasi). Tidak mengubah routing,
  sehingga petugas dapat mengklasifikasikan bertahap sementara alur lama tetap berjalan.

Otorisasi PERUBAHAN klasifikasi (default DENY), diperiksa di server setiap GET/POST halaman pengelolaan dan sekali
lagi di dalam transaksi `klasifikasikan`:
    saklar pengelolaan hidup  DAN  AUTH_WAJIB=True  DAN  request.user login + aktif  DAN
    izin `faskes.klasifikasi_jenis_faskes` yang DIBERIKAN EKSPLISIT (langsung atau lewat grup; status superuser
    saja tidak cukup).
Mode demo tanpa login (AUTH_WAJIB=False) tidak pernah boleh mengubah klasifikasi: aktor sistem `system-demo` bukan
petugas. Identitas petugas di log selalu `request.user`, tidak pernah dari isian form.

Klasifikasi ikut menyelaraskan `scope_rumah_sakit` (RUMAH_SAKIT -> RUMAH_SAKIT, jenis pasti lainnya ->
NON_RUMAH_SAKIT) agar faskes yang sudah diverifikasi bukan rumah sakit tidak dapat dipakai formulir RS lewat alur lama
bila saklar dimatikan kembali. Perubahan scope ikut tercatat di log yang sama.
"""

from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth.models import Permission
from django.db import transaction
from django.db.models import Q

from apps.accounts.aktor import USERNAME_AKTOR_SISTEM

from . import routing_nama
from .models import JENIS_BUKAN_RS, Faskes, JenisFaskes, LogKlasifikasiFaskes, ScopeRumahSakit, scope_eligible

IZIN_KLASIFIKASI = "faskes.klasifikasi_jenis_faskes"
IZIN_APP_LABEL, IZIN_CODENAME = IZIN_KLASIFIKASI.split(".")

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

# Dasar keputusan formulir yang dicatat pada kredensial (`Kredensial.dasar_formulir`). "" = histori / alur lama.
DASAR_TERVERIFIKASI = "TERVERIFIKASI"  # klasifikasi resmi petugas (Faskes.jenis_faskes) menentukan formulir
DASAR_NAMA = "NAMA"  # penanda pada nama faskes (jenis belum diverifikasi); BUKAN klasifikasi resmi
DASAR_DEFAULT_RS = "DEFAULT_RS"  # nama tanpa penanda -> RS sebagai default routing; BUKAN klasifikasi resmi
# Faskes baru (tidak ada di daftar master): jenis dan formulir DIPILIH pengguna (apps.faskes.faskes_baru); tanpa routing.
DASAR_FASKES_BARU = "FASKES_BARU"
DASAR_FORMULIR = (DASAR_TERVERIFIKASI, DASAR_NAMA, DASAR_DEFAULT_RS, DASAR_FASKES_BARU)
ASAL_PENGELOLAAN = "pengelolaan_klasifikasi"
# Asal yang boleh dikirim halaman klasifikasi (hanya konteks audit, bukan kontrol akses).
ASAL_HALAMAN = (ASAL_BUAT_KREDENSIAL, ASAL_PENGELOLAAN)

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
PESAN_NAMA_AMBIGU = (
    "Nama faskes {nama} ({kode}) mengandung penanda jenis yang bertentangan ({penanda}) atau bertentangan dengan "
    "cakupan yang tercatat, dan jenisnya belum diverifikasi. Klasifikasi oleh petugas berwenang diperlukan "
    "sebelum kredensial dapat dibuat."
)
KETERANGAN_NAMA = "Diarahkan ke {formulir} berdasarkan penanda pada nama faskes ({penanda}); bukan klasifikasi resmi."
KETERANGAN_DEFAULT_RS = (
    "Nama tanpa penanda jenis: diarahkan ke formulir rumah sakit sebagai routing bawaan; jenis belum diverifikasi."
)


class KlasifikasiError(Exception):
    """Klasifikasi tidak dapat disimpan (pesan aman untuk ditampilkan ke petugas)."""


class KlasifikasiDitolak(KlasifikasiError):
    """Pengguna tidak berwenang, atau fitur tidak aktif."""


class KlasifikasiKedaluwarsa(KlasifikasiError):
    """Klasifikasi faskes sudah diubah orang lain sejak halaman dibuka (form basi)."""


class KlasifikasiTidakValid(KlasifikasiError):
    """Isian tidak sah (jenis di luar pilihan, sama dengan jenis saat ini, alasan kosong/terlalu panjang)."""


def fitur_aktif():
    """Saklar ROUTING (tampilan jenis faskes + aturan pembuatan kredensial berdasarkan jenis)."""
    return bool(settings.KLASIFIKASI_FASKES_AKTIF)


def pengelolaan_aktif():
    """Pengelolaan klasifikasi hanya mungkin bila saklar pengelolaan hidup DAN login wajib aktif (autentikasi sungguhan).

    Tidak bergantung pada saklar routing. Saklar pengelolaan hidup tanpa AUTH_WAJIB tetap MATI (gagal tertutup).
    """
    return bool(settings.KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF) and bool(settings.AUTH_WAJIB)


def punya_izin_eksplisit(user):
    """Izin klasifikasi diberikan eksplisit ke pengguna ini (langsung atau lewat grup). Superuser tidak otomatis lolos."""
    return Permission.objects.filter(
        Q(user=user) | Q(group__user=user), content_type__app_label=IZIN_APP_LABEL, codename=IZIN_CODENAME
    ).exists()


def boleh_mengklasifikasi(user):
    """Pengguna ini boleh mengubah klasifikasi jenis faskes. Default: tidak (deny)."""
    if not pengelolaan_aktif() or user is None:
        return False
    return bool(
        user.is_authenticated
        and user.is_active
        and user.get_username() != USERNAME_AKTOR_SISTEM
        and punya_izin_eksplisit(user)
    )


def formulir_untuk(jenis):
    """Kode formulir untuk jenis faskes, atau None bila jenis belum diverifikasi / belum punya formulir."""
    return FORMULIR_PER_JENIS.get(jenis)


def nama_routing_aktif():
    """Routing bawaan dari nama faskes: butuh ROUTING_NAMA_FASKES_AKTIF DAN saklar routing (klasifikasi) hidup."""
    return fitur_aktif() and bool(settings.ROUTING_NAMA_FASKES_AKTIF)


@dataclass(frozen=True)
class Routing:
    """Keputusan formulir untuk satu faskes saat draft dibuat.

    `formulir`: kode formulir bila diketahui (dapat terisi walau `alasan` menolak karena formulirnya belum tersedia).
    `jenis_snapshot`: nilai `Kredensial.jenis_faskes_snapshot` (RS: jenis master saat ini; Pratama: jenis yang dipakai
    formulir, dari klasifikasi resmi atau dari nama). `dasar`: DASAR_* ("" = alur lama). `alasan`: pesan penolakan
    atau None bila boleh. `keterangan`: penjelasan untuk petugas bila routing bukan dari klasifikasi resmi.
    """

    formulir: str | None
    jenis_snapshot: str
    dasar: str
    alasan: str | None
    keterangan: str = ""
    ambigu: bool = False  # nama bertentangan (dengan dirinya atau dengan cakupan tercatat): perlu ditinjau petugas


def _formulir_tersedia(formulir):
    return formulir in FORMULIR_TERSEDIA or (formulir == FORMULIR_PRATAMA and bool(settings.FORMULIR_PRATAMA_AKTIF))


def routing_dari_nama(faskes, *, pratama_tersedia=None):
    """Keputusan dari NAMA untuk faskes BELUM_DIVERIFIKASI, tanpa melihat saklar routing. Dipakai juga laporan read-only.

    `pratama_tersedia=None` memakai FORMULIR_PRATAMA_AKTIF; laporan memberi True agar kasus ambigu tidak tertutup flag.
    """
    if pratama_tersedia is None:
        pratama_tersedia = _formulir_tersedia(FORMULIR_PRATAMA)
    data = {"nama": faskes.nama_faskes, "kode": faskes.kode_faskes}
    return _routing_dari_nama(faskes, data, pratama_tersedia)


def _routing_dari_nama(faskes, data, pratama_tersedia):
    """Faskes BELUM_DIVERIFIKASI saat routing nama aktif. Tidak membuat keputusan diam-diam pada kasus ambigu.

    - Penanda saling bertentangan, atau bertentangan dengan `scope_rumah_sakit` yang tercatat -> ditolak (ambigu).
    - RS atau tanpa penanda -> formulir RS (default routing) selama cakupan lama mengizinkan (`scope_eligible`).
    - Klinik / Puskesmas / Balai Pengobatan / Praktik Dokter Bersama -> formulir Pratama
      (butuh FORMULIR_PRATAMA_AKTIF; tidak pernah dialihkan ke RS).
    """
    penanda = routing_nama.deteksi_penanda(faskes.nama_faskes)
    scope = faskes.scope_rumah_sakit
    belum = faskes.jenis_faskes

    def ambigu(daftar):
        pesan = PESAN_NAMA_AMBIGU.format(penanda=", ".join(sorted(daftar)) or "-", **data)
        return Routing(None, belum, "", pesan, ambigu=True)

    if len(penanda) > 1 or routing_nama.PENANDA_NEGASI in penanda:
        return ambigu(penanda)
    pratama = {
        routing_nama.PENANDA_KLINIK: JenisFaskes.KLINIK,
        routing_nama.PENANDA_PUSKESMAS: JenisFaskes.PUSKESMAS,
        routing_nama.PENANDA_BALAI_PENGOBATAN: JenisFaskes.BALAI_PENGOBATAN,
        routing_nama.PENANDA_PRAKTIK_DOKTER_BERSAMA: JenisFaskes.PRAKTIK_DOKTER_BERSAMA,
    }
    if penanda and next(iter(penanda)) in pratama:
        (kode,) = penanda
        if scope == ScopeRumahSakit.RUMAH_SAKIT:  # admin pernah menandai RS, nama berkata lain
            return ambigu({kode, routing_nama.PENANDA_RS})
        jenis = pratama[kode]
        keterangan = KETERANGAN_NAMA.format(formulir=LABEL_FORMULIR[FORMULIR_PRATAMA], penanda=kode)
        if not pratama_tersedia:
            alasan = PESAN_FORMULIR_BELUM_TERSEDIA.format(
                jenis=JenisFaskes(jenis).label.lower(), formulir=LABEL_FORMULIR[FORMULIR_PRATAMA], **data
            )
            return Routing(FORMULIR_PRATAMA, jenis, DASAR_NAMA, alasan, keterangan)
        return Routing(FORMULIR_PRATAMA, jenis, DASAR_NAMA, None, keterangan)
    # RS atau tanpa penanda. Cakupan lama yang menyatakan bukan RS (atau mode ketat) tetap berlaku: tidak ada default RS.
    if scope == ScopeRumahSakit.NON_RUMAH_SAKIT and penanda:
        return ambigu({routing_nama.PENANDA_RS, "NON_RUMAH_SAKIT"})
    if not scope_eligible(scope):
        return Routing(None, belum, "", PESAN_BUKAN_RS.format(**data))
    if penanda:
        return Routing(
            FORMULIR_RS, belum, DASAR_NAMA, None,
            KETERANGAN_NAMA.format(formulir=LABEL_FORMULIR[FORMULIR_RS], penanda=routing_nama.PENANDA_RS),
        )
    return Routing(FORMULIR_RS, belum, DASAR_DEFAULT_RS, None, KETERANGAN_DEFAULT_RS)


def tentukan_routing(faskes):
    """Formulir mana yang dipakai untuk `faskes` + dasarnya. SATU-SATUNYA tempat keputusan routing (backend).

    Urutan prioritas:
    1. Saklar routing mati: aturan lama (cakupan rumah sakit), selalu formulir RS, pesan sama persis seperti sebelumnya;
       jenis non-RS definitif tetap ditolak. Nama faskes tidak dipakai.
    2. Jenis TERVERIFIKASI (apa pun nama faskesnya): formulir mengikuti jenis (`FORMULIR_PER_JENIS`).
    3. Jenis BELUM_DIVERIFIKASI: bila ROUTING_NAMA_FASKES_AKTIF mati -> ditolak (perlu klasifikasi petugas); bila hidup ->
       `_routing_dari_nama`. Tidak ada tulis ke master pada semua jalur ini.
    """
    data = {"nama": faskes.nama_faskes, "kode": faskes.kode_faskes}
    jenis = faskes.jenis_faskes
    if not fitur_aktif():
        if jenis in JENIS_BUKAN_RS:
            return Routing(None, jenis, "", PESAN_JENIS_BUKAN_RS.format(jenis=JenisFaskes(jenis).label.lower(), **data))
        if not scope_eligible(faskes.scope_rumah_sakit):
            return Routing(None, jenis, "", PESAN_BUKAN_RS.format(**data))
        return Routing(FORMULIR_RS, jenis, "", None)
    if jenis == JenisFaskes.BELUM_DIVERIFIKASI:
        if not nama_routing_aktif():
            return Routing(None, jenis, "", PESAN_BELUM_DIVERIFIKASI.format(**data))
        return _routing_dari_nama(faskes, data, _formulir_tersedia(FORMULIR_PRATAMA))
    label_jenis = JenisFaskes(jenis).label.lower()
    formulir = formulir_untuk(jenis)
    if formulir is None:
        return Routing(None, jenis, "", PESAN_TANPA_FORMULIR.format(jenis=label_jenis, **data))
    if not _formulir_tersedia(formulir):
        alasan = PESAN_FORMULIR_BELUM_TERSEDIA.format(jenis=label_jenis, formulir=LABEL_FORMULIR[formulir], **data)
        return Routing(formulir, jenis, DASAR_TERVERIFIKASI, alasan)
    return Routing(formulir, jenis, DASAR_TERVERIFIKASI, None)


def alasan_tidak_bisa_dibuat(faskes):
    """Alasan (teks) faskes ini belum dapat dipakai membuat kredensial, atau None bila boleh. Lihat `tentukan_routing`.

    Saat saklar klasifikasi mati, jenis yang sudah ditetapkan non-RS selalu ditolak oleh alur RS, apa pun
    `scope_rumah_sakit`-nya. Saklar mati: selain itu aturan lama cakupan rumah sakit, pesan sama persis dengan sebelumnya.
    Saklar hidup: berdasarkan jenis faskes terverifikasi; belum diverifikasi TIDAK PERNAH dianggap rumah sakit kecuali
    melalui routing nama yang eksplisit (ROUTING_NAMA_FASKES_AKTIF), yang dicatat sebagai bukan klasifikasi resmi.
    """
    return tentukan_routing(faskes).alasan


def info_jenis(faskes):
    """Ringkasan jenis faskes untuk tampilan (API dropdown / halaman). Membaca saja."""
    routing = tentukan_routing(faskes)
    formulir = routing.formulir if fitur_aktif() else formulir_untuk(faskes.jenis_faskes)
    return {
        "jenis": faskes.jenis_faskes,
        "jenis_label": faskes.get_jenis_faskes_display(),
        "terverifikasi": faskes.jenis_faskes != JenisFaskes.BELUM_DIVERIFIKASI,
        "formulir": formulir or "",
        "formulir_label": LABEL_FORMULIR.get(formulir, ""),
        "bisa_dibuat": routing.alasan is None,
        "keterangan": routing.alasan or routing.keterangan,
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
