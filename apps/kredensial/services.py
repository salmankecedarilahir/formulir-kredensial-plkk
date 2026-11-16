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
from apps.faskes import faskes_baru, klasifikasi
from apps.faskes.models import Faskes, KantorCabang, SumberFaskes
from apps.sarpras.models import AspekSarpras, LogSarpras
from apps.sdm.models import (
    AspekSDM,
    DokterRekapSIP,
    DokterTerverifikasi,
    KandidatDokter,
    LogDaftarDokter,
    VerifikasiDaftarDokter,
)

from . import pin
from .models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK, Kredensial, StatusKredensial

logger = logging.getLogger(__name__)


class KredensialError(Exception):
    """Aturan pembuatan/perubahan kredensial dilanggar."""


class FaskesTidakEligible(KredensialError):
    pass


class FaskesBaruTidakValid(KredensialError):
    """Isian faskes baru tidak sah atau fitur faskes baru tidak aktif (diperiksa ulang di server)."""


class NomorPengajuanBentrok(KredensialError):
    """Nomor pengajuan (versi) bentrok berulang kali karena pengiriman bersamaan; tidak ada data yang dibuat."""


PESAN_FASKES_BARU_LEWAT_ALUR_BARU = (
    "Faskes baru yang belum terverifikasi hanya dapat dipakai melalui pilihan “+ Faskes Baru / Tidak Ada di Daftar”."
)

# Percobaan menetapkan nomor pengajuan bila INSERT bentrok dengan constraint unik faskes + periode + versi.
PERCOBAAN_NOMOR_PENGAJUAN = 5


def nomor_pengajuan_berikutnya(faskes, periode):
    """Nomor pengajuan (kolom `versi`) berikutnya untuk faskes + periode: nomor terbesar yang ada + 1 (1 bila belum ada).

    `versi` pada Kredensial = nomor urut pengajuan untuk faskes + periode yang sama (1, 2, 3, ...). Pengajuan baru
    adalah draft KOSONG yang berdiri sendiri: tidak menyalin isian, dokumen, nilai, maupun kepemilikan pengajuan lain.
    Celah nomor diperbolehkan. Bila pengajuan bernomor TERTINGGI dihapus (Hapus Draft: hanya draft tanpa export), nomornya
    dapat dipakai lagi oleh pengajuan berikutnya; ID (pk) tidak pernah dipakai ulang dan tetap menjadi identitas unik.
    """
    terbesar = Kredensial.objects.filter(faskes=faskes, periode=periode).aggregate(m=models.Max("versi"))["m"]
    return (terbesar or 0) + 1


@transaction.atomic
def buat_kredensial(*, faskes, periode, dibuat_oleh=None, pemilik_browser=None):
    """Buat draft kredensial (pengajuan baru) beserta baris identitas dan aspek (legalitas, SDM, Sarpras, lainnya) kosongnya.

    Menolak faskes yang ditandai bukan rumah sakit. Faskes + periode yang sudah memiliki pengajuan TIDAK ditolak:
    pengajuan baru mendapat nomor berikutnya dan berdiri sendiri (lihat `_buat_draft`); pengajuan lama tidak diubah.

    Guard jenis faskes ditegakkan DI SINI (bukan hanya di form/UI) dan selalu terhadap keadaan database, bukan objek
    `faskes` yang diterima pemanggil: baris faskes dikunci (SELECT ... FOR UPDATE) lalu dibaca ulang, sehingga objek
    basi atau klasifikasi/scope yang diubah bersamaan tidak menghasilkan kredensial untuk faskes yang kini tidak
    boleh (jenis non-RS selalu ditolak; saklar hidup: belum diverifikasi juga ditolak). Pemanggil yang menyerahkan
    objek basi tidak dapat melewati guard.

    Hanya untuk faskes MASTER (routing otomatis). Entri faskes baru ditolak: formulirnya dipilih pengguna lewat
    `buat_kredensial_faskes_baru`, tidak pernah dirutekan dari nama.
    """
    faskes = Faskes.objects.select_for_update().get(pk=faskes.pk)
    if faskes.is_faskes_baru:
        raise FaskesTidakEligible(PESAN_FASKES_BARU_LEWAT_ALUR_BARU)
    routing = klasifikasi.tentukan_routing(faskes)  # satu keputusan: formulir + dasar (nama tidak mengubah master)
    if routing.alasan:
        raise FaskesTidakEligible(routing.alasan)
    return _buat_draft(
        faskes, periode, dibuat_oleh,
        jenis_formulir=routing.formulir, jenis_faskes_snapshot=routing.jenis_snapshot, dasar_formulir=routing.dasar,
        pemilik_browser=pemilik_browser,
    )


@transaction.atomic
def buat_kredensial_faskes_baru(*, kantor, nama, jenis, formulir, periode, dibuat_oleh=None, pemilik_browser=None):
    """Buat draft kredensial untuk faskes yang TIDAK ADA di daftar master (ALUR B), dengan formulir pilihan pengguna.

    Semua isian diperiksa ulang di sini (bukan hanya di form): saklar FASKES_BARU_AKTIF, nama (dirapikan), jenis faskes,
    jenis formulir dan ketersediaannya. Kode faskes TIDAK diterima dari pengguna (faskes baru belum punya kode). Kantor
    Cabang dikunci (SELECT ... FOR UPDATE) agar pengiriman bersamaan untuk kantor yang sama diproses berurutan.

    Entri faskes baru (Faskes bersumber FASKES_BARU, jenis master tetap belum diverifikasi) dipakai ulang bila kantor +
    nama (tanpa beda huruf besar/kecil) sudah tercatat, beserta kodenya (kode sementara "BARU-...", atau kode yang dulu
    diisi pengguna pada versi sebelumnya), sehingga pengajuan berikutnya untuk faskes baru + periode yang sama mendapat
    nomor pengajuan berikutnya seperti faskes master (tidak ditolak). Entri baru diberi kode sementara (`faskes_baru.kode_sementara`). Master tidak
    pernah diubah. Jenis pilihan pengguna disimpan di `jenis_faskes_snapshot`, formulir di `jenis_formulir`, dasar
    FASKES_BARU. Peringatan (kombinasi tidak lazim, nama mirip) adalah urusan form: konfirmasinya tidak mengubah aturan
    di sini.
    """
    if not faskes_baru.fitur_aktif():
        raise FaskesBaruTidakValid("Pembuatan kredensial untuk faskes baru tidak aktif.")
    nama = faskes_baru.rapikan_nama(nama)
    galat = faskes_baru.galat_nama(nama)
    if galat:
        raise FaskesBaruTidakValid(galat)
    galat = faskes_baru.galat_pilihan(jenis, formulir)
    if galat:
        raise FaskesBaruTidakValid(" ".join(galat.values()))

    kantor = KantorCabang.objects.select_for_update().select_related("wilayah").get(pk=kantor.pk)
    faskes = _entri_faskes_baru(kantor, nama)
    if faskes is None:
        faskes = _buat_entri_faskes_baru(kantor, nama, faskes_baru.kode_sementara)
    return _buat_draft(
        faskes, periode, dibuat_oleh,
        jenis_formulir=formulir, jenis_faskes_snapshot=jenis, dasar_formulir=klasifikasi.DASAR_FASKES_BARU,
        pemilik_browser=pemilik_browser,
    )


def _entri_faskes_baru(kantor, nama):
    ada = faskes_baru.entri_untuk(kantor, nama)
    return Faskes.objects.select_for_update().get(pk=ada.pk) if ada else None


def _buat_entri_faskes_baru(kantor, nama, buat_kode, percobaan=5):
    for _ in range(percobaan):
        try:
            with transaction.atomic():  # savepoint: kode/nama bentrok tidak membatalkan transaksi luar
                return Faskes.objects.create(
                    wilayah=kantor.wilayah, kantor=kantor, kode_faskes=buat_kode(), nama_faskes=nama,
                    sumber=SumberFaskes.FASKES_BARU,
                )
        except IntegrityError:
            ada = _entri_faskes_baru(kantor, nama)  # dibuat bersamaan oleh pengiriman lain: pakai entri itu
            if ada is not None:
                return ada
    raise FaskesBaruTidakValid("Kode sementara faskes baru tidak dapat dibuat. Coba lagi.")


def _buat_draft(faskes, periode, dibuat_oleh, *, jenis_formulir, jenis_faskes_snapshot, dasar_formulir, pemilik_browser=None):
    """Draft pengajuan BARU + baris isian kosong sesuai formulir. Dipanggil di dalam transaksi dengan baris faskes terkunci.

    Faskes + periode yang sudah memiliki pengajuan TIDAK ditolak: pengajuan baru mendapat nomor berikutnya
    (`nomor_pengajuan_berikutnya`, disimpan di kolom `versi`) dan ID (pk) sendiri. Pengajuan lain tidak dibaca isinya,
    tidak diubah, dan tidak disalin; kepemilikannya juga tidak berpindah (`pemilik_browser` hanya milik pengajuan baru).

    Konkurensi: pemanggil mengunci baris faskes (SELECT ... FOR UPDATE), sehingga pembuatan bersamaan untuk faskes yang
    sama diserialkan dan masing-masing melihat nomor yang sudah di-commit. Constraint unik faskes + periode + versi tetap
    menjadi pengaman terakhir: bila INSERT tetap bentrok (mis. baris dibuat lewat jalur lain tanpa kunci), nomor dihitung
    ulang dalam savepoint, paling banyak PERCOBAAN_NOMOR_PENGAJUAN kali.

    `pemilik_browser` = hash identitas browser pembuat (apps.kredensial.pemilik), disimpan dalam INSERT yang sama.
    """
    for _ in range(PERCOBAAN_NOMOR_PENGAJUAN):
        nomor = nomor_pengajuan_berikutnya(faskes, periode)
        try:
            with transaction.atomic():  # savepoint: gagal unik tidak membatalkan transaksi luar
                kredensial = Kredensial.objects.create(
                    faskes=faskes, periode=periode, versi=nomor, status=StatusKredensial.DRAFT, dibuat_oleh=dibuat_oleh,
                    jenis_formulir=jenis_formulir, jenis_faskes_snapshot=jenis_faskes_snapshot,
                    dasar_formulir=dasar_formulir, pemilik_browser=pemilik_browser,
                )
            break
        except IntegrityError:
            # Hanya bentrok nomor pengajuan yang dicoba ulang; pelanggaran constraint lain tetap dilempar.
            if not Kredensial.objects.filter(faskes=faskes, periode=periode, versi=nomor).exists():
                raise
    else:
        raise NomorPengajuanBentrok("Pengajuan sedang dibuat bersamaan untuk faskes yang sama. Coba kirim ulang.")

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
    # Rekap SIP Dokter mengacu dokumen sumber; dihapus sebelum dokumen.
    _hapus(DokterRekapSIP.objects.filter(kredensial=kredensial))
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
            # Entri faskes baru yang tidak lagi dipakai kredensial mana pun ikut dihapus (master tidak pernah).
            Faskes.objects.faskes_baru().filter(pk=kredensial.faskes_id, kredensial__isnull=True).delete()
        except ProtectedError as exc:
            # Mis. PDF resmi dibuat bersamaan, atau relasi baru yang belum ditangani di sini.
            logger.error("Kredensial %s tidak dapat dihapus: masih dirujuk model %s.", kredensial_id, sorted({type(o).__name__ for o in exc.protected_objects}))
            raise KredensialTidakBisaDihapus(
                "Kredensial tidak dapat dihapus karena masih memiliki data terkait (mungkin PDF resmi baru saja dibuat)."
            ) from None
        transaction.on_commit(lambda: _hapus_file_setelah_commit(nama_berkas))
    return ringkasan, kode, status_awal
