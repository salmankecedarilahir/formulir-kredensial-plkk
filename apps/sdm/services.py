"""Alur daftar dokter aktif dan Aspek SDM (dipisah dari view agar mudah diuji).

    upload_daftar_dokter      validasi file (aturan Tahap 3) -> Dokumen DAFTAR_DOKTER_AKTIF baru (current);
                              beberapa file boleh current sekaligus (multi-dokumen)
    proses_daftar_dokter      ekstraksi/OCR lokal (HasilEkstraksi append-only) -> parser -> KandidatDokter
    simpan_perubahan_kandidat / tambah_dokter_manual / hapus_kandidat / pulihkan_kandidat
    gabungkan_duplikat / tetap_pisah
    konfirmasi_tahap_1        semua masalah Tahap 1 harus selesai -> snapshot TAHAP_1 (append-only)
    kembali_ke_tahap_1        membuka lagi salinan kerja; snapshot lama tetap tersimpan
    konfirmasi_final          snapshot FINAL disalin dari snapshot TAHAP_1 yang direview
    simpan_aspek_sdm          pilihan manual; "Simpan & Lanjutkan" mewajibkan daftar FINAL, semua butir
                              terjawab, dan jumlah dokter umum yang memiliki aturan nilai

ALUR INPUT JUMLAH (credential baru; lihat AspekSDM.memakai_daftar_dokter): tanpa kandidat/verifikasi.
    upload_rekap_sip          SATU dokumen "Rekap SIP Dokter" (current; upload baru menggantikan)
    ekstrak_teks_rekap_sip    ekstraksi teks opsional (informasi pendukung; tidak membuat dokter, tidak menilai)
    simpan_aspek_sdm(jumlah=) jumlah dokter umum + 17 spesialis (bilangan bulat >= 0, tanpa batas atas bisnis);
                              "Simpan & Lanjutkan" mewajibkan Rekap SIP, semua jumlah terisi, semua pilihan terjawab

Semua perubahan pada daftar dokter dicatat di LogDaftarDokter. Tidak ada fungsi yang
menerima id kredensial dari luar: kredensial selalu objek yang sudah diambil view dari URL,
dan setiap kandidat/dokumen diperiksa kepemilikannya terhadap kredensial tersebut.
"""

import logging
from collections import Counter

from django.db import transaction
from django.utils import timezone

from apps.documents import services as dokumen_services
from apps.documents.models import Dokumen, JenisDokumen, StatusEkstraksi, StatusProses
from apps.faskes.klasifikasi import FORMULIR_PRATAMA
from apps.kredensial import services as kredensial_services
from apps.scoring import sdm as aturan

from . import katalog
from .duplikat import deteksi_duplikat, kunci_pasangan
from .models import (
    FIELD_KERJA,
    AksiLog,
    AspekSDM,
    DokterTerverifikasi,
    JawabanSDM,
    KandidatDokter,
    LogDaftarDokter,
    StatusDaftarDokter,
    StatusKandidat,
    SumberKandidat,
    TahapVerifikasi,
    VerifikasiDaftarDokter,
)

logger = logging.getLogger(__name__)

DAFTAR_DOKTER = JenisDokumen.DAFTAR_DOKTER_AKTIF
REKAP_SIP = JenisDokumen.REKAP_SIP_DOKTER

# Batas TEKNIS penyimpanan (kolom PositiveBigIntegerField), bukan batas bisnis: jumlah dokter tidak dibatasi
# selain ini. Nilai di atasnya ditolak dengan pesan jelas agar tidak menjadi galat database.
JUMLAH_BATAS_TEKNIS = 2**63 - 1
# Pesan yang TAMPIL ke pengguna untuk dokter umum 0/6. Kondisi backend yang memerlukan konfirmasi (scoring/sdm.py) tidak
# berubah; hanya redaksinya dinetralkan agar tidak menyebut angka batas maupun alasan penilaian.
PESAN_JUMLAH_UMUM_KONFIRMASI = "Jumlah dokter umum perlu dikonfirmasi sebelum dapat dilanjutkan."
PESAN_REKAP_BELUM_ADA = (
    "Rekap SIP Dokter belum ada. Upload SIP dokter pada Aspek Legalitas, atau upload file rekap pada bagian Rekap SIP "
    "Dokter."
)
PESAN_REKAP_BELUM_DIKONFIRMASI = (
    "Rekap SIP Dokter belum dikonfirmasi. Periksa tabel rekap lalu tekan Konfirmasi rekap & isi jumlah dokter."
)
# Sertifikasi yang dijawab Ya wajib disertai file sertifikatnya (dilampirkan pada PDF export; tanpa OCR).
JENIS_BUKTI_SERTIFIKASI = {
    "sertifikasi_hiperkes": JenisDokumen.SERTIFIKAT_HIPERKES,
    "sertifikasi_ak3": JenisDokumen.SERTIFIKAT_AK3,
    "sertifikasi_acls": JenisDokumen.SERTIFIKAT_ACLS,
    "sertifikasi_atls": JenisDokumen.SERTIFIKAT_ATLS,
    "sertifikasi_btls": JenisDokumen.SERTIFIKAT_BTLS,
}
PESAN_BUKTI_SERTIFIKASI = "Jawaban Ya memerlukan file sertifikat. Upload sertifikatnya atau pilih Tidak."
PESAN_JUMLAH_KOSONG = "Isi jumlah (isi 0 bila tidak ada)."
PESAN_ALUR_JUMLAH_TERPAKAI = (
    "Credential ini sudah memakai input jumlah dokter; daftar dokter per orang tidak digunakan lagi."
)
PESAN_ALUR_DAFTAR_LAMA = "Credential ini memakai daftar dokter lama; Rekap SIP Dokter dan input jumlah tidak digunakan."
PESAN_TERKUNCI_TAHAP_1 = (
    "Daftar dokter sudah dikonfirmasi pada Verifikasi Tahap 1. Pilih \"Kembali ke Verifikasi Tahap 1\" "
    "untuk mengubahnya."
)
PESAN_SDM_LANJUT = "Data SDM berhasil disimpan. Lanjutkan pengisian Aspek Sarana dan Prasarana."
LABEL_YA_TENAGA_KESEHATAN = "Ada"
LABEL_YA_LAINNYA = "Ya"


class SDMError(Exception):
    """Aksi ditolak oleh aturan alur SDM (pesan untuk ditampilkan ke admin)."""


class SDMTidakValid(SDMError):
    """Validasi gagal. `errors` = {nama field atau "__all__": [pesan]}."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(" ".join(v) for v in errors.values()))


# ---------------------------------------------------------------------------
# Bantuan umum
# ---------------------------------------------------------------------------


def aspek_sdm(kredensial):
    aspek, _ = AspekSDM.objects.get_or_create(kredensial=kredensial)
    return aspek


def _pastikan_bisa_diedit(kredensial):
    if not kredensial.formulir_bisa_diedit:
        raise SDMError(f"Kredensial berstatus {kredensial.get_status_display()}; data SDM tidak dapat diubah.")


def _pastikan_tahap_1_terbuka(kredensial, aspek=None):
    _pastikan_bisa_diedit(kredensial)
    aspek = aspek or aspek_sdm(kredensial)
    if aspek.status_daftar_dokter != StatusDaftarDokter.TAHAP_1:
        raise SDMError(PESAN_TERKUNCI_TAHAP_1)
    return aspek


def _log(kredensial, aksi, oleh, **kwargs):
    return LogDaftarDokter.objects.create(kredensial=kredensial, aksi=aksi, oleh=oleh, pada=timezone.now(), **kwargs)


def _pastikan_milik(kredensial, *objek):
    for obj in objek:
        if obj is None or obj.kredensial_id != kredensial.pk:
            raise SDMError("Data tidak ditemukan pada kredensial ini.")


def dokumen_daftar_dokter(kredensial, *, current=True):
    return (
        Dokumen.objects.filter(kredensial=kredensial, jenis=DAFTAR_DOKTER, is_current=current)
        .select_related("diupload_oleh")
        .prefetch_related("hasil_ekstraksi")
        .order_by("diupload_pada", "pk")
    )


def normalisasi_klasifikasi(kategori, spesialisasi="", spesialisasi_lainnya=""):
    """(kategori, spesialisasi, spesialisasi_lainnya) yang konsisten; nilai tak dikenal -> kosong/belum."""
    if kategori not in dict(katalog.KATEGORI_DOKTER):
        kategori = katalog.BELUM_TERKLASIFIKASI
    if kategori != katalog.DOKTER_SPESIALIS or spesialisasi not in dict(katalog.SPESIALISASI):
        spesialisasi = ""
    lainnya = (spesialisasi_lainnya or "").strip()[:100] if spesialisasi == katalog.SPESIALISASI_LAINNYA else ""
    return kategori, spesialisasi, lainnya


def _nilai_kerja(kandidat):
    return {nama: getattr(kandidat, nama) for nama in FIELD_KERJA}


def _field_diubah(kandidat):
    """Field kerja yang berbeda dari saran OCR (kosong untuk kandidat yang ditambah manual)."""
    if kandidat.sumber != SumberKandidat.OCR:
        return []
    saran = {
        "nama": kandidat.nama_ocr,
        "kategori": kandidat.kategori_saran,
        "spesialisasi": kandidat.spesialisasi_saran,
        "spesialisasi_lainnya": kandidat.spesialisasi_lainnya_saran,
        "status_aktif": kandidat.status_aktif_saran,
    }
    return [nama for nama in FIELD_KERJA if getattr(kandidat, nama) != saran[nama]]


def _bersihkan_data_kandidat(data):
    nama = " ".join(str(data.get("nama") or "").split())[:200]
    if sum(ch.isalpha() for ch in nama) < 2:
        raise SDMError("Nama dokter wajib diisi.")
    kategori, spesialisasi, lainnya = normalisasi_klasifikasi(
        data.get("kategori"), data.get("spesialisasi") or "", data.get("spesialisasi_lainnya") or ""
    )
    return {
        "nama": nama,
        "kategori": kategori,
        "spesialisasi": spesialisasi,
        "spesialisasi_lainnya": lainnya,
        "status_aktif": bool(data.get("status_aktif")),
    }


# ---------------------------------------------------------------------------
# Upload & ekstraksi
# ---------------------------------------------------------------------------


def upload_daftar_dokter(*, kredensial, berkas, oleh):
    """Simpan satu file daftar dokter (PDF/JPG/JPEG/PNG) sebagai dokumen current baru.

    Validasi file, nama UUID, dan storage privat mengikuti upload_dokumen Tahap 3. Dokumen
    lain tetap current (daftar dokter boleh terdiri dari beberapa file).
    """
    aspek = _pastikan_tahap_1_terbuka(kredensial)
    if aspek.punya_input_jumlah:
        raise SDMError(PESAN_ALUR_JUMLAH_TERPAKAI)
    dokumen = dokumen_services.upload_dokumen(kredensial=kredensial, jenis=DAFTAR_DOKTER, berkas=berkas, oleh=oleh)
    _log(
        kredensial,
        AksiLog.UPLOAD,
        oleh,
        dokumen=dokumen,
        data={"nama_file_asli": dokumen.nama_file_asli, "sha256": dokumen.sha256, "ukuran_byte": dokumen.ukuran_byte},
    )
    return dokumen


def buat_kandidat_dari_ekstraksi(hasil, *, oleh):
    """KandidatDokter dari keluaran parser pada HasilEkstraksi (yang tidak pernah diubah)."""
    dokumen = hasil.dokumen
    baris = hasil.field_terparsing.get("dokter") if isinstance(hasil.field_terparsing, dict) else None
    objek = []
    for item in baris or []:
        if not isinstance(item, dict):
            continue
        nama = " ".join(str(item.get("nama") or "").split())[:200]
        if not nama:
            continue
        kategori, spesialisasi, lainnya = normalisasi_klasifikasi(
            item.get("kategori"), item.get("spesialisasi") or "", item.get("spesialisasi_lainnya") or ""
        )
        aktif = item.get("status_aktif") is not False
        objek.append(
            KandidatDokter(
                kredensial=dokumen.kredensial,
                dokumen=dokumen,
                hasil_ekstraksi=hasil,
                nomor_baris=item.get("nomor_baris") if isinstance(item.get("nomor_baris"), int) else None,
                teks_baris=str(item.get("teks_baris") or "")[:500],
                sumber=SumberKandidat.OCR,
                nama_ocr=nama,
                kategori_saran=kategori,
                spesialisasi_saran=spesialisasi,
                spesialisasi_lainnya_saran=lainnya,
                status_aktif_saran=aktif,
                gelar_terdeteksi=[str(g) for g in item.get("gelar") or []][:10],
                catatan_parser=[str(c) for c in item.get("catatan") or []][:10],
                confidence=hasil.confidence,
                nama=nama,
                kategori=kategori,
                spesialisasi=spesialisasi,
                spesialisasi_lainnya=lainnya,
                status_aktif=aktif,
                dibuat_oleh=oleh,
            )
        )
    return KandidatDokter.objects.bulk_create(objek)


def proses_daftar_dokter(dokumen, *, oleh, paksa_ocr=False):
    """Ekstraksi teks/OCR lokal satu dokumen daftar dokter lalu buat kandidat dari hasil parser.

    Ekstraksi ulang hanya bila dokumen belum memiliki kandidat yang dipakai (mis. OCR
    sebelumnya gagal), agar kandidat yang sudah direview tidak terduplikasi. Mengembalikan
    (HasilEkstraksi, [KandidatDokter]).
    """
    kredensial = dokumen.kredensial
    _pastikan_tahap_1_terbuka(kredensial)
    if dokumen.jenis != DAFTAR_DOKTER:
        raise SDMError("Dokumen ini bukan daftar dokter aktif.")
    if not dokumen.is_current:
        raise SDMError("Dokumen ini sudah dikeluarkan dari daftar; ekstraksi hanya untuk dokumen aktif.")
    if dokumen.kandidat_dokter.filter(status=StatusKandidat.DIPAKAI).exists():
        raise SDMError(
            "Dokumen ini sudah memiliki kandidat dokter. Ekstraksi ulang hanya untuk dokumen yang belum "
            "memiliki kandidat (hapus kandidatnya, atau keluarkan dokumen lalu upload ulang)."
        )
    try:
        hasil = dokumen_services.proses_ekstraksi(dokumen, paksa_ocr=paksa_ocr)
    except dokumen_services.DokumenError as exc:
        raise SDMError(str(exc)) from exc
    with transaction.atomic():
        kandidat = buat_kandidat_dari_ekstraksi(hasil, oleh=oleh) if hasil.status == StatusEkstraksi.BERHASIL else []
        _log(
            kredensial,
            AksiLog.EKSTRAKSI,
            oleh,
            dokumen=dokumen,
            data={
                "hasil_ekstraksi": hasil.pk,
                "status": hasil.status,
                "metode": hasil.metode,
                "parser": hasil.parser,
                "jumlah_kandidat": len(kandidat),
            },
        )
    logger.info("Daftar dokter %s: %d kandidat dibuat (ekstraksi %s).", dokumen.pk, len(kandidat), hasil.pk)
    return hasil, kandidat


def keluarkan_dokumen(dokumen, *, oleh):
    """Keluarkan dokumen dari daftar (mis. salah file): dokumen tidak current lagi (file & data
    tetap disimpan sebagai histori) dan kandidat dari dokumen tersebut ditandai DIHAPUS."""
    kredensial = dokumen.kredensial
    with transaction.atomic():
        _pastikan_tahap_1_terbuka(kredensial)
        dokumen = Dokumen.objects.select_for_update().get(pk=dokumen.pk)
        if dokumen.jenis != DAFTAR_DOKTER or not dokumen.is_current:
            raise SDMError("Dokumen daftar dokter aktif tidak ditemukan.")
        dokumen.is_current = False
        dokumen.diganti_pada = timezone.now()
        dokumen.save(update_fields=["is_current", "diganti_pada", "updated_at"])
        kandidat = list(dokumen.kandidat_dokter.filter(status=StatusKandidat.DIPAKAI))
        for k in kandidat:
            k.status = StatusKandidat.DIHAPUS
            k.diubah_oleh = oleh
            k.save(update_fields=["status", "diubah_oleh", "updated_at"])
        _log(kredensial, AksiLog.KELUARKAN_DOKUMEN, oleh, dokumen=dokumen, data={"kandidat_dihapus": [k.pk for k in kandidat]})
    return len(kandidat)


# ---------------------------------------------------------------------------
# Verifikasi Tahap 1: ubah, tambah, hapus, duplikat
# ---------------------------------------------------------------------------


def simpan_perubahan_kandidat(kredensial, perubahan, *, oleh):
    """Simpan perubahan nilai kerja kandidat. `perubahan` = [(KandidatDokter, data)].

    Hanya kandidat milik `kredensial` yang masih dipakai. Raw extraction tidak disentuh.
    Mengembalikan jumlah kandidat yang berubah.
    """
    berubah = 0
    with transaction.atomic():
        _pastikan_tahap_1_terbuka(kredensial)
        for kandidat, data in perubahan:
            _pastikan_milik(kredensial, kandidat)
            if not kandidat.dipakai:
                raise SDMError(f"Kandidat {kandidat.nama} sudah dihapus/digabung; pulihkan dahulu untuk mengubahnya.")
            sebelum = _nilai_kerja(kandidat)
            sesudah = _bersihkan_data_kandidat(data)
            if sesudah == sebelum:
                continue
            for nama, nilai in sesudah.items():
                setattr(kandidat, nama, nilai)
            kandidat.field_diubah = _field_diubah(kandidat)
            kandidat.diedit_manual = bool(kandidat.field_diubah)
            kandidat.diubah_oleh = oleh
            kandidat.save()
            _log(kredensial, AksiLog.UBAH_KANDIDAT, oleh, kandidat=kandidat, data={"sebelum": sebelum, "sesudah": sesudah})
            berubah += 1
    return berubah


def tambah_dokter_manual(kredensial, data, *, oleh):
    """Tambah dokter yang tidak terbaca OCR (sumber MANUAL)."""
    with transaction.atomic():
        aspek = _pastikan_tahap_1_terbuka(kredensial)
        if aspek.punya_input_jumlah:
            raise SDMError(PESAN_ALUR_JUMLAH_TERPAKAI)
        nilai = _bersihkan_data_kandidat(data)
        kandidat = KandidatDokter.objects.create(
            kredensial=kredensial, sumber=SumberKandidat.MANUAL, dibuat_oleh=oleh, diubah_oleh=oleh, **nilai
        )
        _log(kredensial, AksiLog.TAMBAH_MANUAL, oleh, kandidat=kandidat, data={"sesudah": nilai})
    return kandidat


def _ubah_status(kandidat, status, *, oleh, digabung_ke=None):
    kandidat.status = status
    kandidat.digabung_ke = digabung_ke
    kandidat.diubah_oleh = oleh
    kandidat.save(update_fields=["status", "digabung_ke", "diubah_oleh", "updated_at"])


def hapus_kandidat(kredensial, kandidat, *, oleh):
    """Tandai kandidat bukan dokter / salah baca (DIHAPUS). Baris tidak dihapus dari database."""
    with transaction.atomic():
        _pastikan_tahap_1_terbuka(kredensial)
        _pastikan_milik(kredensial, kandidat)
        if not kandidat.dipakai:
            raise SDMError("Kandidat ini sudah dihapus atau digabung.")
        _ubah_status(kandidat, StatusKandidat.DIHAPUS, oleh=oleh)
        _log(kredensial, AksiLog.HAPUS_KANDIDAT, oleh, kandidat=kandidat, data={"nama": kandidat.nama})


def pulihkan_kandidat(kredensial, kandidat, *, oleh):
    with transaction.atomic():
        _pastikan_tahap_1_terbuka(kredensial)
        _pastikan_milik(kredensial, kandidat)
        if kandidat.dipakai:
            raise SDMError("Kandidat ini masih dipakai.")
        sebelum = {"status": kandidat.status, "digabung_ke": kandidat.digabung_ke_id}
        _ubah_status(kandidat, StatusKandidat.DIPAKAI, oleh=oleh)
        _log(kredensial, AksiLog.PULIHKAN_KANDIDAT, oleh, kandidat=kandidat, data={"sebelum": sebelum})


def pasangan_tetap_pisah(kredensial):
    """Pasangan kandidat (kunci_pasangan) yang sudah diputuskan admin "Tetap pisah"."""
    return frozenset(
        kunci_pasangan(a, b)
        for a, b in LogDaftarDokter.objects.filter(kredensial=kredensial, aksi=AksiLog.TETAP_PISAH).values_list(
            "kandidat_id", "kandidat_lain_id"
        )
    )


def kandidat_dipakai(kredensial):
    return list(KandidatDokter.objects.filter(kredensial=kredensial, status=StatusKandidat.DIPAKAI).select_related("dokumen"))


def duplikat_belum_diputuskan(kredensial, kandidat=None):
    kandidat = kandidat_dipakai(kredensial) if kandidat is None else kandidat
    return deteksi_duplikat(kandidat, pasangan_tetap_pisah(kredensial))


def _pasangan(kredensial, a, b):
    _pastikan_milik(kredensial, a, b)
    if a.pk == b.pk:
        raise SDMError("Pilih dua kandidat yang berbeda.")
    if not (a.dipakai and b.dipakai):
        raise SDMError("Kedua kandidat harus masih dipakai.")


def gabungkan_duplikat(kredensial, *, dipertahankan, digabung, oleh):
    """Gabungkan duplikat: `digabung` ditandai DIGABUNG ke `dipertahankan` (tidak dihapus)."""
    with transaction.atomic():
        _pastikan_tahap_1_terbuka(kredensial)
        _pasangan(kredensial, dipertahankan, digabung)
        _ubah_status(digabung, StatusKandidat.DIGABUNG, oleh=oleh, digabung_ke=dipertahankan)
        _log(
            kredensial,
            AksiLog.GABUNG_DUPLIKAT,
            oleh,
            kandidat=digabung,
            kandidat_lain=dipertahankan,
            data={"digabung": digabung.nama, "dipertahankan": dipertahankan.nama},
        )


def tetap_pisah(kredensial, a, b, *, oleh):
    """Catat keputusan admin bahwa dua kandidat adalah dokter berbeda."""
    with transaction.atomic():
        _pastikan_tahap_1_terbuka(kredensial)
        _pasangan(kredensial, a, b)
        pertama, kedua = sorted((a, b), key=lambda k: k.pk)
        if kunci_pasangan(a.pk, b.pk) in pasangan_tetap_pisah(kredensial):
            return
        _log(
            kredensial, AksiLog.TETAP_PISAH, oleh, kandidat=pertama, kandidat_lain=kedua,
            data={"nama": [pertama.nama, kedua.nama]},
        )  # fmt: skip


# ---------------------------------------------------------------------------
# Ringkasan jumlah
# ---------------------------------------------------------------------------


def hitung_ringkasan(dokter):
    """Jumlah per kategori dan per spesialisasi dari baris yang DIHITUNG sebagai dokter aktif.

    `dokter` = objek dengan kategori/spesialisasi/spesialisasi_lainnya (sudah difilter:
    dipakai, tidak digabung/dihapus, status aktif). Duplikat yang sudah digabung tidak ikut.
    """
    dokter = list(dokter)
    kategori = Counter(d.kategori for d in dokter)
    per_spesialisasi = Counter(d.spesialisasi for d in dokter if d.kategori == katalog.DOKTER_SPESIALIS)
    lain = Counter(
        (d.spesialisasi_lainnya or "Spesialisasi lain")
        for d in dokter
        if d.kategori == katalog.DOKTER_SPESIALIS and d.spesialisasi == katalog.SPESIALISASI_LAINNYA
    )
    return {
        "dokter_umum": kategori[katalog.DOKTER_UMUM],
        "dokter_spesialis": kategori[katalog.DOKTER_SPESIALIS],
        "dokter_lainnya": kategori[katalog.DOKTER_LAINNYA],
        "belum_terklasifikasi": kategori[katalog.BELUM_TERKLASIFIKASI],
        "total": len(dokter),
        "per_spesialisasi": {kode: per_spesialisasi[kode] for kode in katalog.KODE_SPESIALISASI_RESMI},
        "spesialis_lain": per_spesialisasi[katalog.SPESIALISASI_LAINNYA],
        "spesialis_tanpa_spesialisasi": per_spesialisasi[""],
        "spesialisasi_lain": dict(sorted(lain.items())),
    }


def _dihitung_kandidat(kandidat):
    return [k for k in kandidat if k.dipakai and k.status_aktif]


# ---------------------------------------------------------------------------
# Verifikasi Tahap 1 -> Review -> Verifikasi Tahap 2 (final)
# ---------------------------------------------------------------------------


def masalah_tahap_1(kredensial, *, kandidat=None, dokumen=None, duplikat=None):
    """Daftar masalah yang harus diselesaikan sebelum Verifikasi Tahap 1 (kosong = siap)."""
    dokumen = list(dokumen_daftar_dokter(kredensial)) if dokumen is None else dokumen
    kandidat = kandidat_dipakai(kredensial) if kandidat is None else [k for k in kandidat if k.dipakai]
    duplikat = duplikat_belum_diputuskan(kredensial, kandidat) if duplikat is None else duplikat
    masalah = []
    if not dokumen:
        masalah.append("Belum ada dokumen daftar dokter aktif yang diupload.")
    belum_diproses = [d for d in dokumen if d.status_proses in (StatusProses.UPLOADED, StatusProses.PROCESSING)]
    if belum_diproses:
        masalah.append(
            "Dokumen belum diekstraksi: " + ", ".join(d.nama_file_asli for d in belum_diproses) + ". Jalankan ekstraksi/OCR."
        )
    if not _dihitung_kandidat(kandidat):
        masalah.append("Belum ada dokter aktif pada daftar. Tambahkan dokter (dari OCR atau manual).")

    def _nama(daftar):
        nama = ", ".join(k.nama for k in daftar[:5])
        return nama + (f", dan {len(daftar) - 5} lainnya" if len(daftar) > 5 else "")

    belum = [k for k in kandidat if k.status_aktif and k.kategori == katalog.BELUM_TERKLASIFIKASI]
    if belum:
        masalah.append(f"{len(belum)} dokter aktif masih Belum terklasifikasi: {_nama(belum)}.")
    tanpa_sp = [k for k in kandidat if k.kategori == katalog.DOKTER_SPESIALIS and not k.spesialisasi]
    if tanpa_sp:
        masalah.append(f"{len(tanpa_sp)} dokter spesialis belum dipilih spesialisasinya: {_nama(tanpa_sp)}.")
    lain_kosong = [k for k in kandidat if k.spesialisasi == katalog.SPESIALISASI_LAINNYA and not k.spesialisasi_lainnya]
    if lain_kosong:
        masalah.append(f"{len(lain_kosong)} dokter dengan spesialisasi lain belum disebutkan spesialisasinya: {_nama(lain_kosong)}.")
    if duplikat:
        masalah.append(f"{len(duplikat)} kemungkinan duplikat belum diputuskan (Gabungkan atau Tetap pisah).")
    return masalah


def _dokumen_sumber(dokumen):
    return [{"id": d.pk, "nama_file_asli": d.nama_file_asli, "sha256": d.sha256} for d in dokumen]


def _baris_snapshot(kandidat):
    return {
        "kandidat": kandidat,
        "dokumen_id": kandidat.dokumen_id,
        "hasil_ekstraksi_id": kandidat.hasil_ekstraksi_id,
        "nomor_baris": kandidat.nomor_baris,
        "sumber": kandidat.sumber,
        "nama_ocr": kandidat.nama_ocr,
        "kategori_saran": kandidat.kategori_saran,
        "spesialisasi_saran": kandidat.spesialisasi_saran,
        "nama": kandidat.nama,
        "kategori": kandidat.kategori,
        "spesialisasi": kandidat.spesialisasi,
        "spesialisasi_lainnya": kandidat.spesialisasi_lainnya,
        "status_aktif": kandidat.status_aktif,
        "confidence": kandidat.confidence,
        "status_kandidat": kandidat.status,
        "digabung_ke_id": kandidat.digabung_ke_id,
        "diedit_manual": kandidat.diedit_manual,
        "field_diubah": list(kandidat.field_diubah or []),
        "dokumen_sip_id": kandidat.dokumen_sip_id,
    }


def _kunci_aspek(kredensial):
    aspek_sdm(kredensial)  # pastikan baris ada sebelum dikunci
    return AspekSDM.objects.select_for_update().get(kredensial=kredensial)


def _kosongkan_nilai(aspek):
    aspek.nilai_aspek_a = None
    aspek.rincian_nilai = {}
    aspek.daftar_final_dinilai = None
    aspek.dinilai_pada = None
    aspek.dinilai_oleh = None


def konfirmasi_tahap_1(kredensial, *, oleh):
    """Konfirmasi Verifikasi Tahap 1: snapshot TAHAP_1 dari seluruh kandidat (termasuk yang dihapus/digabung)."""
    with transaction.atomic():
        aspek = _kunci_aspek(kredensial)
        _pastikan_tahap_1_terbuka(kredensial, aspek)
        dokumen = list(dokumen_daftar_dokter(kredensial))
        semua = list(KandidatDokter.objects.filter(kredensial=kredensial).select_for_update())
        masalah = masalah_tahap_1(kredensial, kandidat=semua, dokumen=dokumen)
        if masalah:
            raise SDMTidakValid({"__all__": masalah})
        ringkasan = hitung_ringkasan(_dihitung_kandidat(semua))
        snapshot = VerifikasiDaftarDokter.objects.create(
            kredensial=kredensial,
            tahap=TahapVerifikasi.TAHAP_1,
            dokumen_sumber=_dokumen_sumber(dokumen),
            ringkasan=ringkasan,
            diverifikasi_oleh=oleh,
            diverifikasi_pada=timezone.now(),
        )
        DokterTerverifikasi.objects.bulk_create(DokterTerverifikasi(verifikasi=snapshot, **_baris_snapshot(k)) for k in semua)
        aspek.verifikasi_tahap_1 = snapshot
        aspek.daftar_final = None
        _kosongkan_nilai(aspek)
        aspek.save()
        _log(kredensial, AksiLog.VERIFIKASI_TAHAP_1, oleh, verifikasi=snapshot, data={"ringkasan": ringkasan})
    return snapshot


def kembali_ke_tahap_1(kredensial, *, oleh):
    """Buka lagi Verifikasi Tahap 1 (dari Review Final, atau membuka kembali daftar final).

    Snapshot TAHAP_1/FINAL lama tetap tersimpan sebagai histori; daftar final tidak lagi
    berlaku sehingga Aspek SDM harus difinalisasi ulang.
    """
    with transaction.atomic():
        aspek = _kunci_aspek(kredensial)
        _pastikan_bisa_diedit(kredensial)
        status = aspek.status_daftar_dokter
        if status == StatusDaftarDokter.TAHAP_1:
            raise SDMError("Daftar dokter masih pada Verifikasi Tahap 1.")
        data = {"dari": status, "verifikasi_tahap_1": aspek.verifikasi_tahap_1_id, "daftar_final": aspek.daftar_final_id}
        aspek.verifikasi_tahap_1 = None
        aspek.daftar_final = None
        _kosongkan_nilai(aspek)
        aspek.save()
        kredensial_services.tandai_data_berubah(kredensial)  # daftar final dibuka kembali: Aspek SDM harus difinalisasi ulang
        _log(kredensial, AksiLog.KEMBALI_TAHAP_1, oleh, data=data)


def baris_dihitung(verifikasi):
    return [d for d in verifikasi.dokter.all() if d.dihitung]


def konfirmasi_final(kredensial, *, tahap_1, oleh):
    """KONFIRMASI DAFTAR DOKTER FINAL (Verifikasi Tahap 2).

    `tahap_1` = id snapshot TAHAP_1 yang ditampilkan di Review Final (penanda versi, bukan
    sumber kepemilikan): bila tidak sama dengan snapshot yang sedang menunggu review milik
    kredensial ini, finalisasi ditolak. Baris final disalin dari snapshot tersebut.
    """
    with transaction.atomic():
        aspek = _kunci_aspek(kredensial)
        _pastikan_bisa_diedit(kredensial)
        status = aspek.status_daftar_dokter
        if status == StatusDaftarDokter.TAHAP_1:
            raise SDMError("Verifikasi Tahap 1 belum dikonfirmasi. Selesaikan Tahap 1 terlebih dahulu.")
        if status == StatusDaftarDokter.FINAL:
            raise SDMError("Daftar dokter sudah final.")
        sumber = aspek.verifikasi_tahap_1
        if str(sumber.pk) != str(tahap_1) or sumber.kredensial_id != kredensial.pk:
            raise SDMError("Daftar yang direview sudah berubah. Muat ulang halaman Review Final lalu periksa kembali.")
        baris = list(sumber.dokter.all())
        dihitung = [d for d in baris if d.dihitung]
        if not dihitung or any(d.kategori == katalog.BELUM_TERKLASIFIKASI for d in dihitung):
            raise SDMError("Daftar Tahap 1 tidak valid untuk difinalkan. Kembali ke Verifikasi Tahap 1.")
        final = VerifikasiDaftarDokter.objects.create(
            kredensial=kredensial,
            tahap=TahapVerifikasi.FINAL,
            berdasarkan=sumber,
            dokumen_sumber=sumber.dokumen_sumber,
            ringkasan=hitung_ringkasan(dihitung),
            diverifikasi_oleh=oleh,
            diverifikasi_pada=timezone.now(),
        )
        salin = [f.attname for f in DokterTerverifikasi._meta.concrete_fields if f.attname not in ("id", "verifikasi_id", "created_at", "updated_at")]
        DokterTerverifikasi.objects.bulk_create(
            DokterTerverifikasi(verifikasi=final, **{nama: getattr(d, nama) for nama in salin}) for d in baris
        )
        aspek.daftar_final = final
        _kosongkan_nilai(aspek)
        aspek.save()
        kredensial_services.tandai_data_berubah(kredensial)  # daftar final baru: nilai (a) tercatat dikosongkan
        _log(kredensial, AksiLog.VERIFIKASI_FINAL, oleh, verifikasi=final, data={"ringkasan": final.ringkasan})
    return final


# ---------------------------------------------------------------------------
# Alur input jumlah (credential baru): Rekap SIP Dokter + jumlah dokter
# ---------------------------------------------------------------------------


def rekap_sip_current(kredensial):
    """Dokumen Rekap SIP Dokter yang berlaku (current), atau None."""
    return (
        Dokumen.objects.filter(kredensial=kredensial, jenis=REKAP_SIP, is_current=True)
        .select_related("diupload_oleh")
        .prefetch_related("hasil_ekstraksi")
        .first()
    )


def _pastikan_alur_jumlah(kredensial):
    aspek = aspek_sdm(kredensial)
    if aspek.memakai_daftar_dokter:
        raise SDMError(PESAN_ALUR_DAFTAR_LAMA)
    return aspek


def upload_rekap_sip(*, kredensial, berkas, oleh):
    """Simpan SATU dokumen Rekap SIP Dokter (PDF/JPG/JPEG/PNG; PDF boleh multi-halaman) sebagai dokumen current.

    Upload baru menggantikan rekap sebelumnya (file lama tetap tersimpan). Tidak ada ekstraksi otomatis,
    tidak ada dokter yang dibuat, dan tidak memengaruhi nilai: rekap hanya menjadi syarat kelengkapan.
    """
    _pastikan_bisa_diedit(kredensial)
    if kredensial.jenis_formulir != FORMULIR_PRATAMA:  # Formulir Pratama selalu memakai Rekap SIP Dokter
        _pastikan_alur_jumlah(kredensial)
    return dokumen_services.upload_dokumen(kredensial=kredensial, jenis=REKAP_SIP, berkas=berkas, oleh=oleh)


def ekstrak_teks_rekap_sip(dokumen, *, paksa_ocr=False):
    """Ekstraksi teks OPSIONAL Rekap SIP Dokter (informasi pendukung).

    Memakai pipeline dokumen yang ada (text layer PDF, lalu OCR lokal bila diaktifkan). HasilEkstraksi bersifat
    append-only. TIDAK membuat KandidatDokter/dokter individual dan TIDAK memengaruhi nilai. Bila OCR dinonaktifkan
    (OCR_DINONAKTIFKAN) atau gagal, hasilnya GAGAL dengan pesan; dokumen tetap sah dan diperiksa manual.
    """
    if dokumen.jenis != REKAP_SIP or not dokumen.is_current:
        raise SDMError("Dokumen ini bukan Rekap SIP Dokter yang berlaku.")
    _pastikan_alur_jumlah(dokumen.kredensial)
    return dokumen_services.proses_ekstraksi(dokumen, paksa_ocr=paksa_ocr)


def ringkasan_jumlah(aspek):
    """Ringkasan jumlah dari input (bentuk sama dengan `hitung_ringkasan`); nilai None = belum diisi.

    `dokter_spesialis`/`total` hanya terisi bila seluruh jumlah yang dibutuhkan sudah diisi. Dokter
    "lainnya"/belum terklasifikasi/spesialisasi lain tidak ada pada alur ini (selalu 0).
    """
    isi = aspek.jumlah()
    per_spesialisasi = {kode: isi[nama] for kode, nama in katalog.FIELD_JUMLAH_SPESIALIS.items()}
    umum = isi[katalog.FIELD_JUMLAH_DOKTER_UMUM]
    spesialis = None if any(v is None for v in per_spesialisasi.values()) else sum(per_spesialisasi.values())
    return {
        "dokter_umum": umum,
        "dokter_spesialis": spesialis,
        "dokter_lainnya": 0,
        "belum_terklasifikasi": 0,
        "total": None if umum is None or spesialis is None else umum + spesialis,
        "per_spesialisasi": per_spesialisasi,
        "spesialis_lain": 0,
        "spesialis_tanpa_spesialisasi": 0,
        "spesialisasi_lain": {},
    }


def jumlah_belum_diisi(aspek, jumlah=None):
    """Nama field jumlah yang masih kosong (dari `jumlah` bila diberikan, selain itu dari data tersimpan)."""
    isi = aspek.jumlah() if jumlah is None else {**aspek.jumlah(), **jumlah}
    return [nama for nama in katalog.FIELD_JUMLAH if isi[nama] is None]


def bersihkan_jumlah(jumlah):
    """Validasi jumlah dari luar: {nama field: int >= 0 | None}. Tanpa batas atas bisnis.

    Hanya field dikenal yang diterima. Bukan bilangan bulat / negatif ditolak; angka di atas batas TEKNIS
    penyimpanan ditolak dengan pesan jelas. `bool` bukan bilangan.
    """
    errors, bersih = {}, {}
    for nama, nilai in jumlah.items():
        if nama not in katalog.FIELD_JUMLAH:
            errors[nama] = ["Isian jumlah tidak dikenal."]
        elif nilai is None:
            bersih[nama] = None
        elif isinstance(nilai, bool) or not isinstance(nilai, int):
            errors[nama] = ["Jumlah harus bilangan bulat."]
        elif nilai < 0:
            errors[nama] = ["Jumlah tidak boleh negatif."]
        elif nilai > JUMLAH_BATAS_TEKNIS:
            errors[nama] = ["Angka terlalu besar untuk disimpan."]
        else:
            bersih[nama] = nilai
    if errors:
        raise SDMTidakValid(errors)
    return bersih


def _masalah_input_jumlah(kredensial, aspek, jumlah):
    """{field: [pesan]} syarat "Simpan & Lanjutkan" alur input jumlah (kosong = terpenuhi)."""
    from .rekap import status_rekap  # rekap.py memakai modul ini

    errors = {}
    umum = []
    ada_baris, dikonfirmasi = status_rekap(kredensial, aspek)
    if ada_baris and not dikonfirmasi:
        umum.append(PESAN_REKAP_BELUM_DIKONFIRMASI)
    elif not ada_baris and rekap_sip_current(kredensial) is None:
        umum.append(PESAN_REKAP_BELUM_ADA)
    for nama in jumlah_belum_diisi(aspek, jumlah):
        errors[nama] = [PESAN_JUMLAH_KOSONG]
    isi = aspek.jumlah() if jumlah is None else {**aspek.jumlah(), **jumlah}
    jumlah_umum = isi[katalog.FIELD_JUMLAH_DOKTER_UMUM]
    if jumlah_umum == 0:  # kondisi sama dengan aturan nilai; hanya redaksi pesan yang netral
        umum.append(PESAN_JUMLAH_UMUM_KONFIRMASI)
    if umum:
        errors["__all__"] = umum
    return errors


# ---------------------------------------------------------------------------
# Penilaian & pilihan manual
# ---------------------------------------------------------------------------


def bukti_sertifikasi(kredensial):
    """{field sertifikasi: Dokumen current} untuk sertifikat yang sudah diupload."""
    per_jenis = {
        d.jenis: d
        for d in Dokumen.objects.filter(
            kredensial=kredensial, jenis__in=JENIS_BUKTI_SERTIFIKASI.values(), is_current=True
        ).select_related("diupload_oleh")
    }
    return {nama: per_jenis[jenis] for nama, jenis in JENIS_BUKTI_SERTIFIKASI.items() if jenis in per_jenis}


def bukti_sertifikasi_kurang(kredensial, jawaban):
    """Field sertifikasi yang dijawab Ya tetapi belum ada file sertifikatnya."""
    ya = [nama for nama in JENIS_BUKTI_SERTIFIKASI if jawaban.get(nama) == JawabanSDM.YA]
    if not ya:
        return []
    ada = bukti_sertifikasi(kredensial)
    return [nama for nama in ya if nama not in ada]


def label_ya(nama):
    tenaga_kesehatan = {n for n, _ in katalog.TENAGA_KESEHATAN_MANUAL}
    return LABEL_YA_TENAGA_KESEHATAN if nama in tenaga_kesehatan else LABEL_YA_LAINNYA


def ringkasan_final(aspek):
    """Ringkasan jumlah dokter yang dipakai penilaian.

    Credential lama: dari daftar final yang berlaku (None bila belum final). Credential baru: dari input jumlah
    (selalu dict; nilai None = belum diisi).
    """
    if not aspek.memakai_daftar_dokter:
        return ringkasan_jumlah(aspek)
    if aspek.daftar_final_id is None:
        return None
    return hitung_ringkasan(baris_dihitung(aspek.daftar_final))


def evaluasi_sdm(kredensial, *, aspek=None, jawaban=None, ringkasan=None):
    """Hasil nilai Aspek SDM (apps.scoring.sdm.HasilNilaiSDM) dari jumlah dokter + pilihan manual."""
    aspek = aspek or aspek_sdm(kredensial)
    jawaban = aspek.jawaban() if jawaban is None else jawaban
    ringkasan = ringkasan_final(aspek) if ringkasan is None else ringkasan
    return aturan.hitung_nilai_aspek_sdm(
        jumlah_dokter_umum=ringkasan["dokter_umum"] if ringkasan else None,
        jumlah_per_spesialisasi=ringkasan["per_spesialisasi"] if ringkasan else None,
        spesialisasi_resmi=katalog.SPESIALISASI_RESMI,
        jawaban_manual=[(nama, AspekSDM.label_item(nama), jawaban.get(nama), label_ya(nama)) for nama in AspekSDM.ITEM],
    )


def validasi_jawaban(jawaban, kredensial, *, lengkap, aspek=None, jumlah=None):
    """{field: [pesan]} (kosong = valid). Simpan Draft: hanya nilai tidak dikenal yang ditolak.

    `jumlah` (alur input jumlah) = isian jumlah yang sedang diajukan {nama field: int | None}; bila None dipakai
    data tersimpan.
    """
    errors = {}
    for nama in AspekSDM.ITEM:
        nilai = jawaban.get(nama) or JawabanSDM.BELUM_DIJAWAB
        if nilai not in JawabanSDM.values:
            errors[nama] = ["Pilihan tidak valid."]
        elif lengkap and nilai == JawabanSDM.BELUM_DIJAWAB:
            errors[nama] = [f"Pilih {label_ya(nama)} atau Tidak."]
    if not lengkap:
        return errors

    aspek = aspek or aspek_sdm(kredensial)
    if not aspek.memakai_daftar_dokter:
        # Alur input jumlah: sertifikasi Ya wajib disertai file sertifikat (alur daftar dokter lama tidak diubah).
        for nama in bukti_sertifikasi_kurang(kredensial, jawaban):
            errors.setdefault(nama, []).append(PESAN_BUKTI_SERTIFIKASI)
        for nama, pesan in _masalah_input_jumlah(kredensial, aspek, jumlah).items():
            errors[nama] = [*errors.get(nama, []), *pesan]
        return errors

    umum = []
    if aspek.daftar_final_id is None:
        umum.append("Daftar dokter aktif belum FINAL. Selesaikan Verifikasi Tahap 1 dan Tahap 2 terlebih dahulu.")
    else:
        dihitung = baris_dihitung(aspek.daftar_final)
        if any(d.kategori == katalog.BELUM_TERKLASIFIKASI for d in dihitung):
            umum.append("Daftar dokter final masih memuat dokter aktif yang Belum terklasifikasi.")
        jumlah_umum = sum(d.kategori == katalog.DOKTER_UMUM for d in dihitung)
        if jumlah_umum == 0:  # kondisi sama dengan aturan nilai; hanya redaksi pesan yang netral
            umum.append(PESAN_JUMLAH_UMUM_KONFIRMASI)
    if umum:
        errors["__all__"] = umum
    return errors


def sdm_lengkap(kredensial):
    """True bila Aspek SDM dapat difinalisasi: (daftar final | Rekap SIP + jumlah), semua butir terjawab, nilai a final."""
    aspek = AspekSDM.objects.filter(kredensial=kredensial).select_related("daftar_final").first()
    if aspek is None:
        return False
    if validasi_jawaban(aspek.jawaban(), kredensial, lengkap=True, aspek=aspek):
        return False
    return evaluasi_sdm(kredensial, aspek=aspek).final


def _rincian(hasil):
    return {
        "status": hasil.status,
        "nilai_aspek": hasil.nilai_aspek,
        "butir": [
            {"kode": b.kode, "label": b.label, "nilai": b.nilai, "status": b.status, "keterangan": b.keterangan}
            for b in hasil.butir
        ],
    }


def simpan_aspek_sdm(kredensial, jawaban, *, oleh, lengkap, jumlah=None):
    """Simpan pilihan manual SDM (dan jumlah dokter pada alur input jumlah).

    - lengkap=False (Simpan Draft): boleh belum lengkap; catatan nilai tercatat dikosongkan.
    - lengkap=True (Simpan & Lanjutkan): seluruh syarat validasi_jawaban wajib terpenuhi; Nilai
      Aspek (a) dihitung dan dicatat. Status kredensial TIDAK diubah.
    - jumlah: {nama field jumlah: int >= 0 | None} hanya untuk credential baru (alur input jumlah); field yang
      tidak disebut tidak diubah. Tidak ada batas atas jumlah.
    """
    _pastikan_bisa_diedit(kredensial)
    with transaction.atomic():
        aspek = _kunci_aspek(kredensial)
        if jumlah is not None:
            if aspek.memakai_daftar_dokter:
                raise SDMError(PESAN_ALUR_DAFTAR_LAMA)
            jumlah = bersihkan_jumlah(jumlah)
        errors = validasi_jawaban(jawaban, kredensial, lengkap=lengkap, aspek=aspek, jumlah=jumlah)
        if errors:
            raise SDMTidakValid(errors)
        sebelum = (aspek.jawaban(), aspek.nilai_aspek_a, aspek.daftar_final_dinilai_id, aspek.jumlah())
        for nama in AspekSDM.ITEM:
            setattr(aspek, nama, jawaban.get(nama) or JawabanSDM.BELUM_DIJAWAB)
        for nama, nilai in (jumlah or {}).items():
            setattr(aspek, nama, nilai)
        aspek.diperbarui_oleh = oleh
        if lengkap:
            hasil = evaluasi_sdm(kredensial, aspek=aspek)
            if not hasil.final:  # penjaga terakhir: nilai a tidak pernah dicatat bila belum final
                raise SDMTidakValid({"__all__": list(hasil.pesan) or ["Nilai Aspek SDM belum dapat difinalisasi."]})
            aspek.nilai_aspek_a = hasil.nilai_aspek
            aspek.rincian_nilai = _rincian(hasil)
            aspek.daftar_final_dinilai = aspek.daftar_final
            aspek.dinilai_pada = timezone.now()
            aspek.dinilai_oleh = oleh
        else:
            _kosongkan_nilai(aspek)
        aspek.save()
        if sebelum != (aspek.jawaban(), aspek.nilai_aspek_a, aspek.daftar_final_dinilai_id, aspek.jumlah()):
            kredensial_services.tandai_data_berubah(kredensial)  # pilihan/jumlah berubah, atau nilai (a) tercatat berubah/ter-reset
    return aspek
