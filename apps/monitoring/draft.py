"""Hapus Draft (SOFT DELETE) dan Pulihkan dari dashboard monitoring, beserta penjaganya di sisi formulir cabang.

Aturan:
- Hanya akun dengan izin monitoring DAN izin `monitoring.kelola_draft` yang diberikan SECARA EKSPLISIT (langsung atau lewat grup;
  superuser tidak otomatis). Hanya POST + CSRF; GET hanya menampilkan halaman konfirmasi.
- Hanya pengajuan berstatus Draft (Kredensial.status = DRAFT; PLKB: belum pernah disimpan dan belum selesai) yang dapat dihapus.
  Status diperiksa ulang di server SETELAH baris pengajuan dikunci (SELECT ... FOR UPDATE), sehingga dua klik/dua tab/dua admin
  bersamaan menghasilkan satu penanda dan satu log; sisanya mendapat pesan "sudah dihapus".
- Soft delete = baris DraftDihapus. Tidak ada UPDATE/DELETE pada pengajuan, isian, lampiran, file Blob, skor, status, nomor
  pengajuan, maupun kepemilikan. Pengajuan lain dari faskes yang sama tidak disentuh.
- Selama dihapus: tidak tampil di daftar/statistik aktif (monitoring dan dashboard cabang); semua route `kredensial/<pk>/...` dan
  `plkb/<uuid>/...` (lihat, ubah, unggah, unduh, PDF, hapus permanen) menjawab halaman "Draft dihapus" (410) untuk pemiliknya.
  Bukan pemilik tetap mendapat 404 seperti sebelumnya (penjaga kepemilikan berjalan lebih dulu).
- Setiap aksi menulis LogDraftMonitoring (tanpa data pribadi isian/dokumen).
"""

import logging
import uuid

from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import render
from django.utils.cache import add_never_cache_headers

from apps.faskes.klasifikasi import DASAR_FASKES_BARU, FORMULIR_PRATAMA
from apps.faskes.models import NAMA_WILAYAH_DEMO
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.kredensial.pin import kunci_klien
from apps.plkb.models import KredensialPLKB

from .akses import APP_LABEL, punya_izin
from .models import DraftDihapus, LogDraftMonitoring

logger = logging.getLogger(__name__)

KODE_IZIN_KELOLA = "kelola_draft"
SUMBER_KREDENSIAL, SUMBER_PLKB = "kredensial", "plkb"
SUMBER_SAH = (SUMBER_KREDENSIAL, SUMBER_PLKB)
PANJANG_ALASAN = 200

PREFIKS_ROUTE_KREDENSIAL = "kredensial/<int:pk>/"
PREFIKS_ROUTE_PLKB = "plkb/<uuid:pk>/"


class AksiDitolak(Exception):
    def __init__(self, pesan, status=409):
        super().__init__(pesan)
        self.pesan, self.status = pesan, status


class DraftSudahDihapus(Http404):
    """Dilempar jalur simpan yang mengunci baris lalu mendapati draft sudah dihapus (balapan dengan Hapus Draft)."""


# --- izin --------------------------------------------------------------------------------------------------------------------


def boleh_kelola(user):
    """Akun monitoring aktif + izin `monitoring.kelola_draft` eksplisit (bukan kewenangan implisit superuser)."""
    if not punya_izin(user):
        return False
    return (
        Permission.objects.filter(content_type__app_label=APP_LABEL, codename=KODE_IZIN_KELOLA)
        .filter(Q(user=user) | Q(group__user=user))
        .exists()
    )


# --- filter (dipakai monitoring dan dashboard cabang) -------------------------------------------------------------------------
# EXISTS (bukan JOIN): aman dipadukan dengan SELECT ... FOR UPDATE di PostgreSQL.


def _ada_penanda_kredensial():
    return Exists(DraftDihapus.objects.filter(kredensial=OuterRef("pk")))


def _ada_penanda_plkb():
    return Exists(DraftDihapus.objects.filter(plkb=OuterRef("pk")))


def kredensial_aktif(qs):
    return qs.filter(~_ada_penanda_kredensial())


def kredensial_dihapus(qs):
    return qs.filter(_ada_penanda_kredensial())


def plkb_aktif(qs):
    return qs.filter(~_ada_penanda_plkb())


def plkb_dihapus(qs):
    return qs.filter(_ada_penanda_plkb())


# --- target ------------------------------------------------------------------------------------------------------------------


def _id_sah(sumber, objek_id):
    if sumber == SUMBER_KREDENSIAL:
        if not str(objek_id).isdigit() or len(str(objek_id)) > 12:
            raise Http404("Pengajuan tidak ditemukan.")
        return int(objek_id)
    if sumber == SUMBER_PLKB:
        try:
            return uuid.UUID(str(objek_id))
        except (ValueError, TypeError, AttributeError):
            raise Http404("Pengajuan tidak ditemukan.") from None
    raise Http404("Pengajuan tidak ditemukan.")


def _qs(sumber):
    """Himpunan yang sama dengan dashboard monitoring (tanpa wilayah demo fiktif)."""
    if sumber == SUMBER_KREDENSIAL:
        return Kredensial.objects.exclude(faskes__wilayah__nama__iexact=NAMA_WILAYAH_DEMO)
    return KredensialPLKB.objects.exclude(wilayah__nama__iexact=NAMA_WILAYAH_DEMO)


def ambil(sumber, objek_id, *, kunci=False):
    pk = _id_sah(sumber, objek_id)
    qs = _qs(sumber)
    if kunci:
        qs = qs.select_for_update(of=("self",))
    try:
        return qs.get(pk=pk)
    except (Kredensial.DoesNotExist, KredensialPLKB.DoesNotExist):
        raise Http404("Pengajuan tidak ditemukan.") from None


def status_kode(objek):
    return objek.status  # Kredensial: kolom; PLKB: properti yang sama dengan monitoring (DRAFT/IN_PROGRESS/READY_FOR_EXPORT)


def penanda(objek):
    if isinstance(objek, KredensialPLKB):
        return DraftDihapus.objects.filter(plkb=objek).select_related("dihapus_oleh").first()
    return DraftDihapus.objects.filter(kredensial=objek).select_related("dihapus_oleh").first()


def ringkasan(objek):
    """Data yang ditampilkan di konfirmasi dan disalin ke log audit (tanpa isian/dokumen)."""
    if isinstance(objek, KredensialPLKB):
        return {
            "sumber": SUMBER_PLKB, "id": str(objek.pk), "id_tampil": f"PLKB-{objek.pk.hex[:8]}", "nama": objek.nama, "kode": "",
            "kategori": "PLKB", "kategori_label": "PLKB", "formulir_label": "Formulir PLKB", "periode": objek.periode,
            "nomor": objek.nomor_pengajuan, "status": objek.status, "status_label": objek.get_status_display(),
            "wilayah": objek.wilayah_snapshot, "kantor": objek.kantor_snapshot,
        }
    if objek.dasar_formulir == DASAR_FASKES_BARU:
        kategori, label = "FASKES_BARU", "Faskes Baru"
    elif objek.jenis_formulir == FORMULIR_PRATAMA:
        kategori, label = "PRATAMA", "Pratama"
    else:
        kategori, label = "RS", "RS"
    return {
        "sumber": SUMBER_KREDENSIAL, "id": str(objek.pk), "id_tampil": f"#{objek.pk}", "nama": objek.nama_faskes_snapshot,
        "kode": objek.kode_faskes_snapshot, "kategori": kategori, "kategori_label": label,
        "formulir_label": "Formulir Pratama" if objek.jenis_formulir == FORMULIR_PRATAMA else "Formulir RS",
        "periode": objek.periode, "nomor": objek.versi, "status": objek.status, "status_label": objek.get_status_display(),
        "wilayah": objek.wilayah_snapshot, "kantor": objek.faskes.kantor.nama if objek.faskes.kantor_id else "",
    }


def _log(request, aksi, data, alasan=""):
    LogDraftMonitoring.objects.create(
        aksi=aksi, sumber=data["sumber"].upper(), objek_id=data["id"], kategori=data["kategori"], nama=data["nama"][:255],
        kode=(data["kode"] or "")[:64], periode=data["periode"], nomor=data["nomor"], status=data["status"],
        akun=request.user, akun_username=request.user.get_username(), klien=kunci_klien(request), alasan=alasan,
    )


# --- aksi --------------------------------------------------------------------------------------------------------------------


def hapus(request, sumber, objek_id, alasan=""):
    """Soft delete satu draft. Mengembalikan ringkasan; AksiDitolak bila bukan Draft / sudah dihapus."""
    alasan = " ".join(str(alasan or "").split())[:PANJANG_ALASAN]
    with transaction.atomic():
        objek = ambil(sumber, objek_id, kunci=True)  # serialkan dengan hapus/pulihkan/simpan lain pada baris yang sama
        data = ringkasan(objek)
        if penanda(objek) is not None:
            raise AksiDitolak("Draft ini sudah dihapus sebelumnya; tidak ada yang diubah.")
        if status_kode(objek) != StatusKredensial.DRAFT:
            raise AksiDitolak(f"Hanya pengajuan berstatus Draft yang dapat dihapus. Status saat ini: {data['status_label']}.")
        tujuan = {"plkb": objek} if sumber == SUMBER_PLKB else {"kredensial": objek}
        try:
            with transaction.atomic():
                DraftDihapus.objects.create(**tujuan, dihapus_oleh=request.user, alasan=alasan)
        except IntegrityError:
            raise AksiDitolak("Draft ini sudah dihapus sebelumnya; tidak ada yang diubah.") from None
        _log(request, LogDraftMonitoring.HAPUS, data, alasan)
    logger.info("Monitoring: draft %s %s dihapus (soft delete) oleh akun %s.", data["sumber"], data["id"], request.user.pk)
    return data


def pulihkan(request, sumber, objek_id):
    """Kembalikan draft yang dihapus. AksiDitolak bila pengajuan tidak sedang dihapus."""
    with transaction.atomic():
        objek = ambil(sumber, objek_id, kunci=True)
        data = ringkasan(objek)
        tujuan = {"plkb": objek} if sumber == SUMBER_PLKB else {"kredensial": objek}
        jumlah, _ = DraftDihapus.objects.filter(**tujuan).delete()
        if not jumlah:
            raise AksiDitolak("Pengajuan ini tidak berada di daftar Draft Dihapus; tidak ada yang diubah.")
        _log(request, LogDraftMonitoring.PULIHKAN, data)
    logger.info("Monitoring: draft %s %s dipulihkan oleh akun %s.", data["sumber"], data["id"], request.user.pk)
    return data


def pastikan_plkb_belum_dihapus(record):
    """Untuk jalur simpan PLKB yang sudah mengunci baris: tolak bila draft dihapus (menutup balapan dengan Hapus Draft)."""
    if DraftDihapus.objects.filter(plkb_id=record.pk).exists():
        raise DraftSudahDihapus("Draft ini sudah dihapus oleh tim monitoring.")


# --- penjaga sisi formulir cabang --------------------------------------------------------------------------------------------


def _halaman_dihapus(request):
    respons = render(request, "monitoring/draft_dihapus_publik.html", status=410)
    add_never_cache_headers(respons)
    return respons


class DraftDihapusMiddleware:
    """Route penyuntingan pengajuan yang di-soft-delete menjawab 410 "Draft dihapus" (tidak dapat dilihat/diubah/diunduh).

    Dipasang SETELAH PemilikBrowserMiddleware: bukan pemilik tetap 404 (keberadaan pengajuan tidak dibocorkan). Untuk PLKB
    kepemilikan diperiksa di sini dengan aturan yang sama dengan view (`plkb.services.terlihat`).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if match is None:
            return None
        route = match.route or ""
        pk = view_kwargs.get("pk")
        if route.startswith(PREFIKS_ROUTE_KREDENSIAL):
            if DraftDihapus.objects.filter(kredensial_id=pk).exists():
                return _halaman_dihapus(request)
        elif route.startswith(PREFIKS_ROUTE_PLKB):
            from apps.plkb import services as plkb_services

            if DraftDihapus.objects.filter(plkb_id=pk).exists() and plkb_services.terlihat(request).filter(pk=pk).exists():
                return _halaman_dihapus(request)
        return None

    def process_exception(self, request, exception):
        if isinstance(exception, DraftSudahDihapus):
            return _halaman_dihapus(request)
        return None
