"""Aturan bisnis kredensial yang dipisahkan dari view/template agar mudah diuji."""

import logging

from django.conf import settings
from django.db import DatabaseError, IntegrityError, models, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.aspek_lainnya.models import AspekLainnya, LogAspekLainnya
from apps.core.konkurensi import PESAN_KONFLIK, konflik_konkurensi, sqlstate
from apps.documents.models import Dokumen, HasilEkstraksi, VerifikasiDokumen
from apps.export_pdf.models import ExportPDF
from apps.faskes import klasifikasi
from apps.faskes.models import Faskes
from apps.sarpras.models import AspekSarpras, LogSarpras
from apps.sdm.models import AspekSDM, DokterTerverifikasi, KandidatDokter, LogDaftarDokter, VerifikasiDaftarDokter

from . import pin
from .models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK, Kredensial, StatusKredensial

logger = logging.getLogger(__name__)


class KredensialError(Exception):
    """Aturan pembuatan/perubahan kredensial dilanggar."""


class FaskesTidakEligible(KredensialError):
    pass


class KredensialSudahAda(KredensialError):
    """Faskes + periode sudah memiliki kredensial; revisi (versi baru) tidak dibuat otomatis."""

    def __init__(self, kredensial):
        self.kredensial = kredensial
        super().__init__(
            f"Kredensial untuk {kredensial.nama_faskes_snapshot} periode {kredensial.periode} sudah ada "
            f"(versi {kredensial.versi}). Pembuatan revisi belum tersedia pada tahap ini."
        )


def _kredensial_terakhir(faskes, periode):
    return Kredensial.objects.filter(faskes=faskes, periode=periode).order_by("-versi").first()


@transaction.atomic
def buat_kredensial(*, faskes, periode, dibuat_oleh=None):
    """Buat draft kredensial (versi 1) beserta baris identitas dan aspek (legalitas, SDM, Sarpras, lainnya) kosongnya.

    Menolak faskes yang ditandai bukan rumah sakit, dan faskes + periode yang
    sudah memiliki kredensial (revisi tidak pernah dibuat otomatis).

    Guard jenis faskes ditegakkan DI SINI (bukan hanya di form/UI) dan selalu terhadap keadaan database, bukan objek
    `faskes` yang diterima pemanggil: baris faskes dikunci (SELECT ... FOR UPDATE) lalu dibaca ulang, sehingga objek
    basi atau klasifikasi/scope yang diubah bersamaan tidak menghasilkan kredensial untuk faskes yang kini tidak
    boleh (jenis non-RS selalu ditolak; saklar hidup: belum diverifikasi juga ditolak). Pemanggil yang menyerahkan
    objek basi tidak dapat melewati guard.
    """
    faskes = Faskes.objects.select_for_update().get(pk=faskes.pk)
    alasan = klasifikasi.alasan_tidak_bisa_dibuat(faskes)
    if alasan:
        raise FaskesTidakEligible(alasan)
    ada = _kredensial_terakhir(faskes, periode)
    if ada is not None:
        raise KredensialSudahAda(ada)

    try:
        with transaction.atomic():  # savepoint: gagal unik tidak membatalkan transaksi luar
            kredensial = Kredensial.objects.create(
                faskes=faskes, periode=periode, status=StatusKredensial.DRAFT, dibuat_oleh=dibuat_oleh,
                jenis_formulir=(klasifikasi.formulir_untuk(faskes.jenis_faskes)
                                if klasifikasi.fitur_aktif() else klasifikasi.FORMULIR_RS),
                jenis_faskes_snapshot=faskes.jenis_faskes,
            )
    except IntegrityError:
        # Admin lain membuat kredensial yang sama pada saat bersamaan.
        ada = _kredensial_terakhir(faskes, periode)
        if ada is None:
            raise
        raise KredensialSudahAda(ada) from None

    if kredensial.jenis_formulir == klasifikasi.FORMULIR_PRATAMA:
        from apps.pratama.models import FormulirPratama
        FormulirPratama.objects.create(kredensial=kredensial)
        return kredensial
    IdentitasPLKK.objects.create(kredensial=kredensial)
    IdentitasPemilik.objects.create(kredensial=kredensial)
    AspekLegalitas.objects.create(kredensial=kredensial)
    AspekSDM.objects.create(kredensial=kredensial)
    AspekSarpras.objects.create(kredensial=kredensial)
    AspekLainnya.objects.create(kredensial=kredensial)
    return kredensial


def tandai_identitas_selesai(kredensial):
    """Maju dari DRAFT ke IN_PROGRESS setelah identitas disimpan lengkap.

    Tidak pernah melangkah lebih jauh dari IN_PROGRESS dan tidak memundurkan
    status yang sudah lebih lanjut. Mengembalikan True bila status berubah.
    """
    if kredensial.status != StatusKredensial.DRAFT:
        return False
    kredensial.status = StatusKredensial.IN_PROGRESS
    kredensial.save(update_fields=["status", "updated_at"])
    return True


def tetapkan_status_dokumen_akhir(kredensial, *, terbaru_bertanda_tangan):
    """Status kredensial menurut dokumen akhir (export PDF resmi + PDF bertanda tangan).

    Dipanggil oleh apps.export_pdf.services HANYA setelah export / upload PDF bertanda tangan berhasil, di dalam
    transaksi yang sama dengan baris export/revisi barunya (gagal -> rollback, status tidak berubah).

    - export berhasil (versi baru = terbaru, dibuat dari data SAAT INI) -> WAITING_SIGNED_DOCUMENT ("Menunggu PDF
      bertanda tangan"), dari status apa pun
    - versi export TERBARU sudah punya PDF bertanda tangan -> COMPLETED ("Selesai"), HANYA bila status saat ini
      WAITING_SIGNED_DOCUMENT, yaitu data belum diedit sejak export terakhir (lihat tandai_data_berubah). Upload untuk
      versi lama, atau saat data sudah diedit (IN_PROGRESS), tidak menyelesaikan kredensial.

    Riwayat export dan PDF bertanda tangan tidak disentuh. Save Draft / Review tidak memanggil fungsi ini.
    Mengembalikan True bila status berubah.
    """
    if terbaru_bertanda_tangan and kredensial.status != StatusKredensial.WAITING_SIGNED_DOCUMENT:
        return False  # COMPLETED hanya dari WAITING (sudah COMPLETED: tidak ada yang perlu diubah)
    target = StatusKredensial.COMPLETED if terbaru_bertanda_tangan else StatusKredensial.WAITING_SIGNED_DOCUMENT
    if kredensial.status == target:
        return False
    kredensial.status = target
    kredensial.save(update_fields=["status", "updated_at"])
    return True


STATUS_DOKUMEN_AKHIR = (StatusKredensial.WAITING_SIGNED_DOCUMENT, StatusKredensial.COMPLETED)


def tandai_data_berubah(kredensial):
    """TITIK SENTRAL: data kredensial berubah setelah dokumen akhir dibuat -> status kembali IN_PROGRESS.

    Dipanggil service tiap section (Identitas, Legalitas + dokumennya, SDM, Sarpras, Aspek Lainnya) HANYA setelah
    perubahan data yang memengaruhi PDF/Review benar-benar tersimpan, di dalam transaksi penyimpanan yang sama
    (validasi/DB gagal -> rollback, status tidak berubah). Hanya WAITING_SIGNED_DOCUMENT dan COMPLETED yang diubah
    (DRAFT, IN_PROGRESS, READY_FOR_EXPORT tidak disentuh). Riwayat export/PDF bertanda tangan tidak disentuh:
    hanya `Kredensial.status` saat ini yang berubah. UPDATE bersyarat, aman terhadap objek `kredensial` yang basi.
    Mengembalikan True bila status berubah.

    Baris kredensial dikunci DULU: export yang sedang berjalan (memegang kunci yang sama) ditunggu sampai commit, lalu
    status dokumen akhir yang baru dibuatnya ikut terbaca. Tanpa kunci ini, perubahan data yang bersamaan dengan export
    tidak mengembalikan status ke IN_PROGRESS (UPDATE bersyarat menilai status lama yang belum di-commit export).
    """
    with transaction.atomic():
        list(Kredensial.objects.select_for_update().filter(pk=kredensial.pk).values_list("pk", flat=True))
        diubah = Kredensial.objects.filter(pk=kredensial.pk, status__in=STATUS_DOKUMEN_AKHIR).update(
            status=StatusKredensial.IN_PROGRESS, updated_at=timezone.now()
        )
    if diubah:
        kredensial.status = StatusKredensial.IN_PROGRESS
    return bool(diubah)


# Hanya kredensial yang belum final yang boleh dihapus. Yang sudah pernah dibuat PDF resminya (ExportPDF) TIDAK
# pernah boleh dihapus, termasuk yang kembali ke "Sedang diisi" karena diedit setelah PDF dibuat: arsip PDF resmi
# dan PDF bertanda tangan adalah catatan yang harus tetap ada.
STATUS_BISA_DIHAPUS = frozenset({StatusKredensial.DRAFT, StatusKredensial.IN_PROGRESS})
PESAN_SUDAH_ADA_PDF = "Kredensial ini sudah pernah dibuat PDF resminya sehingga arsipnya tidak dapat dihapus."


class KredensialTidakBisaDihapus(KredensialError):
    pass


# Izin bawaan Django untuk model Kredensial (dibuat otomatis oleh migrate; tanpa migration baru). Tidak ada pengguna
# yang memilikinya secara default (pengguna login Google dibuat tanpa izin): siapa yang boleh menghapus adalah
# keputusan pemilik project dan diberikan eksplisit per pengguna/grup.
IZIN_HAPUS_KREDENSIAL = "kredensial.delete_kredensial"


def mode_pin():
    """Tanpa login wajib, otorisasi hapus memakai PIN 10 digit (apps.kredensial.pin), bukan izin pengguna."""
    return not settings.AUTH_WAJIB


def hapus_aktif():
    """Saklar EFEKTIF fitur hapus.

    - HAPUS_KREDENSIAL_AKTIF mati -> mati (saklar darurat untuk kedua mode).
    - Login wajib (AUTH_WAJIB) -> aktif; tiap pengguna tetap butuh izin eksplisit (`boleh_menghapus`).
    - Tanpa login -> aktif HANYA bila PIN hapus (HAPUS_DRAFT_SECRET) terkonfigurasi valid; tiap POST wajib PIN.
    """
    if not settings.HAPUS_KREDENSIAL_AKTIF:
        return False
    return True if settings.AUTH_WAJIB else pin.pin_terkonfigurasi()


def boleh_menghapus(user):
    """Boleh membuka/memakai fitur hapus (tombol, halaman konfirmasi, POST).

    Mode login: saklar efektif aktif + login aktif + izin eksplisit (default: tidak). Mode PIN: saklar efektif aktif;
    siapa pun boleh membuka halaman konfirmasi, tetapi penghapusan tetap ditolak tanpa PIN yang benar (view POST).
    """
    if not hapus_aktif():
        return False
    if mode_pin():
        return True
    return bool(
        user is not None
        and user.is_authenticated
        and user.is_active
        and user.has_perm(IZIN_HAPUS_KREDENSIAL)
    )


def alasan_tidak_bisa_dihapus(kredensial):
    """Alasan (teks untuk admin) kredensial tidak boleh dihapus, atau None bila boleh."""
    if kredensial.jenis_formulir != klasifikasi.FORMULIR_RS:
        return "Penghapusan kredensial Pratama belum tersedia; isian dan hasil historis dipertahankan."
    if kredensial.status not in STATUS_BISA_DIHAPUS:
        return (
            f"Kredensial berstatus {kredensial.get_status_display()} sehingga tidak dapat dihapus. "
            "Hanya kredensial berstatus Draft atau Sedang diisi yang boleh dihapus."
        )
    if ExportPDF.objects.filter(kredensial=kredensial).exists():
        return PESAN_SUDAH_ADA_PDF
    return None


def _hapus(queryset):
    """Hapus baris, termasuk model append-only (`AppendOnlyQuerySet.delete` menolak, QuerySet dasar tidak).

    Jalur ini HANYA dipanggil dari `hapus_kredensial` setelah kredensialnya dipastikan belum final dan belum punya
    PDF resmi; tidak ada kode lain yang boleh memakainya.
    """
    models.QuerySet.delete(queryset)


def _hapus_saling_acuan(queryset, kolom):
    """Hapus baris yang saling mengacu lewat FK ke tabel sendiri (PROTECT): yang tidak diacu siapa pun dahulu."""
    while queryset.exists():
        diacu = queryset.exclude(**{f"{kolom}__isnull": True}).values(kolom)
        yang_bebas = queryset.exclude(pk__in=diacu)
        if not yang_bebas.exists():
            raise KredensialTidakBisaDihapus("Data kredensial saling mengacu sehingga tidak dapat dihapus.")
        _hapus(yang_bebas)


def _hapus_isian_dan_jejak(kredensial):
    """Hapus semua baris yang melindungi (PROTECT) kredensial, dari yang paling bergantung ke yang paling dasar.

    Baris dengan CASCADE (identitas, legalitas, SDM, Sarpras, Aspek Lainnya) ikut terhapus bersama kredensial.
    """
    # Alur daftar dokter lama: AspekSDM mengacu snapshot verifikasi, jadi harus lebih dulu.
    _hapus(AspekSDM.objects.filter(kredensial=kredensial))
    _hapus(LogDaftarDokter.objects.filter(kredensial=kredensial))
    _hapus(DokterTerverifikasi.objects.filter(verifikasi__kredensial=kredensial))
    _hapus_saling_acuan(VerifikasiDaftarDokter.objects.filter(kredensial=kredensial), "berdasarkan")
    _hapus_saling_acuan(KandidatDokter.objects.filter(kredensial=kredensial), "digabung_ke")
    # Jejak simpan draft.
    _hapus(LogSarpras.objects.filter(kredensial=kredensial))
    _hapus(LogAspekLainnya.objects.filter(kredensial=kredensial))
    # Dokumen: verifikasi dan hasil ekstraksi saling melindungi, jadi dihapus eksplisit dahulu.
    _hapus(VerifikasiDokumen.objects.filter(dokumen__kredensial=kredensial))
    _hapus(HasilEkstraksi.objects.filter(dokumen__kredensial=kredensial))
    _hapus_saling_acuan(Dokumen.objects.filter(kredensial=kredensial), "menggantikan")


def _hapus_file_setelah_commit(nama_berkas):
    """Hapus file dokumen di storage. Dipanggil setelah transaksi database berhasil; gagal hanya dicatat."""
    storage = Dokumen._meta.get_field("file").storage
    for nama in nama_berkas:
        try:
            storage.delete(nama)
        except OSError as exc:
            logger.error("File dokumen kredensial yang dihapus tidak dapat dihapus dari storage (%s): %s", type(exc).__name__, nama)


def hapus_kredensial(kredensial_id, *, oleh=None, klien=None):
    """Hapus PERMANEN satu kredensial yang belum final beserta seluruh isian, dokumen, dan file-nya.

    Syarat (diperiksa ulang di dalam transaksi): status Draft / Sedang diisi dan belum pernah dibuat PDF resmi.
    Semua baris dihapus dalam satu transaksi (gagal -> tidak ada yang terhapus). File di storage baru dihapus
    SETELAH commit, sehingga baris database tidak pernah menunjuk file yang sudah hilang. Mengembalikan ringkasan
    untuk pesan ke admin: {"nama", "periode", "jumlah_dokumen"}. Hak akses (izin pengguna / PIN) diperiksa pemanggil;
    `oleh` (pengguna login) / `klien` (jejak HMAC klien mode PIN) hanya untuk log audit.

    Konflik konkurensi PostgreSQL (deadlock / serialization failure, mis. bersamaan dengan edit Sarpras atau upload
    dokumen pengganti yang mengunci baris anak) -> transaksi rollback penuh (tidak ada baris maupun file yang terhapus)
    lalu KredensialTidakBisaDihapus dengan pesan "coba lagi". Tanpa retry otomatis. Galat database lain diteruskan.
    """
    try:
        ringkasan, kode, status_awal = _hapus_dalam_transaksi(kredensial_id)
    except DatabaseError as exc:
        if not konflik_konkurensi(exc):
            raise
        logger.warning(
            "Hapus kredensial %s dibatalkan: konflik konkurensi database (SQLSTATE %s); transaksi di-rollback, "
            "tidak ada data atau file yang dihapus.",
            kredensial_id, sqlstate(exc),
        )
        raise KredensialTidakBisaDihapus(PESAN_KONFLIK) from exc
    logger.info(
        "Kredensial %s (%s, status %s) dihapus permanen beserta %d dokumen oleh %s.",
        kredensial_id, kode, status_awal, ringkasan["jumlah_dokumen"],
        f"user id {oleh.pk}" if getattr(oleh, "pk", None) else f"PIN (klien {(klien or '-')[:12]})",
    )
    return ringkasan


def _hapus_dalam_transaksi(kredensial_id):
    with transaction.atomic():
        try:
            kredensial = Kredensial.objects.select_for_update().get(pk=kredensial_id)
        except Kredensial.DoesNotExist:
            raise KredensialError("Kredensial tidak ditemukan atau sudah dihapus.") from None
        alasan = alasan_tidak_bisa_dihapus(kredensial)
        if alasan:
            raise KredensialTidakBisaDihapus(alasan)

        nama_berkas = [nama for nama in Dokumen.objects.filter(kredensial=kredensial).values_list("file", flat=True) if nama]
        ringkasan = {"nama": kredensial.nama_faskes_snapshot, "periode": kredensial.periode, "jumlah_dokumen": len(nama_berkas)}
        status_awal = kredensial.status
        kode = kredensial.kode_faskes_snapshot
        try:
            _hapus_isian_dan_jejak(kredensial)
            kredensial.delete()
        except ProtectedError as exc:
            # Mis. PDF resmi dibuat bersamaan, atau relasi baru yang belum ditangani di sini.
            logger.error("Kredensial %s tidak dapat dihapus: masih dirujuk model %s.", kredensial_id, sorted({type(o).__name__ for o in exc.protected_objects}))
            raise KredensialTidakBisaDihapus(
                "Kredensial tidak dapat dihapus karena masih memiliki data terkait (mungkin PDF resmi baru saja dibuat)."
            ) from None
        transaction.on_commit(lambda: _hapus_file_setelah_commit(nama_berkas))
    return ringkasan, kode, status_awal
