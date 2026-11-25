"""Rekap SIP Dokter (alur input jumlah Aspek SDM).

    simpan_baris(...)             koreksi / tambah / hapus baris oleh petugas
    impor_excel(...)              Template Excel Rekap SIP Dokter (apps/sdm/excel_rekap.py) mengisi tabel rekap:
                                  tambah ke baris yang ada atau ganti seluruh baris (wajib dipilih bila tabel berisi)
    konfirmasi(...)               baris lengkap -> jumlah dokter umum + 17 spesialis mengisi AspekSDM
                                  (Formulir Pratama: butir Dokter umum dan Dokter spesialis, lihat apps/pratama/dokumen.py)
    evaluasi_legalitas(...)       dasar jawaban Ya butir SIP (Aspek Legalitas) dari rekap yang dikonfirmasi

SIP pada Aspek Legalitas hanya lampiran bukti: upload/ganti SIP TIDAK membaca dokumen secara otomatis (OCR SIP
ditiadakan karena format SIP tiap rumah sakit berbeda). Baris lama bersumber SIP (hasil baca otomatis sebelum perubahan
ini) dan HasilEkstraksi aslinya tetap tersimpan. Rekap baru dipakai (jumlah dokter, legalitas SIP) setelah
dikonfirmasi petugas; import Excel bukan verifikasi keaslian SIP. Setiap perubahan baris mengosongkan konfirmasi.
Status konfirmasi disimpan di AspekSDM (RS) atau FormulirPratama (Klinik, Puskesmas, Balai Pengobatan, Praktik Dokter
Bersama).
"""

import logging
from collections import Counter

from django.db import transaction
from django.utils import timezone

from apps.documents import services as dokumen_services
from apps.documents.models import JenisDokumen
from apps.faskes.klasifikasi import FORMULIR_PRATAMA
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import Kredensial

from . import excel_rekap, katalog
from .models import AspekSDM, DokterRekapSIP, SumberRekap
from .services import SDMError, SDMTidakValid, _kosongkan_nilai, _pastikan_alur_jumlah, _pastikan_bisa_diedit, aspek_sdm

logger = logging.getLogger(__name__)

# Parser HasilEkstraksi baca SIP per halaman (data historis sebelum OCR SIP ditiadakan; tidak dibuat lagi).
PARSER_HALAMAN = "sip_halaman/v1"
MODE_TAMBAH, MODE_GANTI = "tambah", "ganti"

# Pilihan "Jenis dokter" pada tabel rekap (satu dropdown): kategori + spesialisasi digabung.
JENIS_UMUM, JENIS_LAIN, AWALAN_SP = katalog.DOKTER_UMUM, katalog.DOKTER_LAINNYA, "SP:"
PILIHAN_JENIS = (
    ("", "-- pilih jenis --"),
    (JENIS_UMUM, "Dokter umum"),
    *((f"{AWALAN_SP}{kode}", f"Spesialis {label[0].lower()}{label[1:]}") for kode, label in katalog.SPESIALISASI_RESMI),
    (f"{AWALAN_SP}{katalog.SPESIALISASI_LAINNYA}", "Spesialis lain (sebutkan)"),
    (JENIS_LAIN, "Dokter gigi / lainnya"),
)


def nilai_jenis(baris):
    """Nilai dropdown "Jenis dokter" untuk satu baris rekap."""
    if baris.kategori == katalog.DOKTER_SPESIALIS:
        return f"{AWALAN_SP}{baris.spesialisasi}" if baris.spesialisasi else ""
    return baris.kategori if baris.kategori in (JENIS_UMUM, JENIS_LAIN) else ""


def klasifikasi_dari_jenis(jenis, lainnya=""):
    """(kategori, spesialisasi, spesialisasi_lainnya) dari nilai dropdown; nilai tak dikenal -> belum terklasifikasi."""
    if jenis in (JENIS_UMUM, JENIS_LAIN):
        return jenis, "", ""
    if jenis.startswith(AWALAN_SP):
        kode = jenis[len(AWALAN_SP):]
        if kode in dict(katalog.SPESIALISASI):
            return katalog.DOKTER_SPESIALIS, kode, (lainnya or "").strip()[:100] if kode == katalog.SPESIALISASI_LAINNYA else ""
    return katalog.BELUM_TERKLASIFIKASI, "", ""


def baris_rekap(kredensial):
    return list(DokterRekapSIP.objects.filter(kredensial=kredensial).select_related("dokumen").order_by("pk"))


def _pratama(kredensial):
    return kredensial.jenis_formulir == FORMULIR_PRATAMA


def _pastikan_alur_rekap(kredensial):
    """Rekap SIP Dokter: Formulir Pratama selalu; RS hanya alur input jumlah (bukan daftar dokter lama)."""
    if not _pratama(kredensial):
        _pastikan_alur_jumlah(kredensial)


def dikonfirmasi_pada(kredensial):
    """Waktu konfirmasi rekap terakhir (None = belum / dikosongkan oleh perubahan baris)."""
    if _pratama(kredensial):
        from apps.pratama.models import FormulirPratama

        model = FormulirPratama
    else:
        model = AspekSDM
    return model.objects.filter(kredensial=kredensial).values_list("rekap_dikonfirmasi_pada", flat=True).first()


def _reset_konfirmasi(kredensial):
    from apps.pratama.models import FormulirPratama

    for model in (AspekSDM, FormulirPratama):
        model.objects.filter(kredensial=kredensial, rekap_dikonfirmasi_pada__isnull=False).update(
            rekap_dikonfirmasi_pada=None, rekap_dikonfirmasi_oleh=None
        )


# ---------------------------------------------------------------------------
# Koreksi admin
# ---------------------------------------------------------------------------

FIELD_BARIS = ("nama", "nomor_sip", "berlaku_sampai", "kategori", "spesialisasi", "spesialisasi_lainnya")


def simpan_baris(kredensial, *, ubah=(), tambah=(), hapus=(), oleh=None):
    """Simpan koreksi tabel rekap. `ubah` = [(baris, data)], `tambah` = [data], `hapus` = [baris].

    `data` = {nama, nomor_sip, berlaku_sampai, kategori, spesialisasi, spesialisasi_lainnya}. Hanya baris milik
    kredensial ini. Perubahan apa pun mengosongkan konfirmasi rekap. Mengembalikan jumlah baris yang berubah.
    """
    _pastikan_bisa_diedit(kredensial)
    _pastikan_alur_rekap(kredensial)
    berubah = 0
    with transaction.atomic():
        for baris in hapus:
            if baris.kredensial_id != kredensial.pk:
                raise SDMError("Data tidak ditemukan pada kredensial ini.")
            baris.delete()
            berubah += 1
        for baris, data in ubah:
            if baris.kredensial_id != kredensial.pk:
                raise SDMError("Data tidak ditemukan pada kredensial ini.")
            if all(getattr(baris, nama) == data[nama] for nama in FIELD_BARIS):
                continue
            for nama in FIELD_BARIS:
                setattr(baris, nama, data[nama])
            baris.diubah_oleh = oleh
            baris.save()
            berubah += 1
        for data in tambah:
            DokterRekapSIP.objects.create(kredensial=kredensial, sumber=SumberRekap.MANUAL, diubah_oleh=oleh,
                                          **{nama: data[nama] for nama in FIELD_BARIS})
            berubah += 1
        if berubah:
            _reset_konfirmasi(kredensial)
            kredensial_services.tandai_data_berubah(kredensial)
    return berubah


def masalah_rekap(baris):
    """Syarat konfirmasi rekap (kosong = siap): minimal satu baris, setiap baris punya nama, Nomor SIP, dan jenis
    dokter. Hanya diperiksa saat konfirmasi; rekap yang sudah dikonfirmasi sebelumnya tidak berubah."""
    if not baris:
        return ["Rekap SIP Dokter masih kosong. Import Template Excel Rekap SIP Dokter atau tambah baris manual."]
    masalah = []
    tanpa_nama = [b for b in baris if not b.nama.strip()]
    if tanpa_nama:
        masalah.append(f"{len(tanpa_nama)} baris belum berisi nama dokter.")
    tanpa_nomor = [b for b in baris if not b.nomor_sip.strip()]
    if tanpa_nomor:
        masalah.append(f"{len(tanpa_nomor)} baris belum berisi Nomor SIP.")
    tanpa_jenis = [b for b in baris if b.kategori == katalog.BELUM_TERKLASIFIKASI
                   or (b.kategori == katalog.DOKTER_SPESIALIS and not b.spesialisasi)]
    if tanpa_jenis:
        masalah.append(f"{len(tanpa_jenis)} baris belum dipilih jenis dokternya.")
    lain_kosong = [b for b in baris if b.spesialisasi == katalog.SPESIALISASI_LAINNYA and not b.spesialisasi_lainnya]
    if lain_kosong:
        masalah.append(f"{len(lain_kosong)} baris spesialis lain belum disebutkan spesialisasinya.")
    return masalah


def hitung_jumlah(baris):
    """{field jumlah AspekSDM: int} dari baris rekap: dokter umum + 17 spesialis resmi (spesialis lain tidak dihitung)."""
    umum = sum(1 for b in baris if b.kategori == katalog.DOKTER_UMUM)
    sp = Counter(b.spesialisasi for b in baris if b.kategori == katalog.DOKTER_SPESIALIS)
    return {katalog.FIELD_JUMLAH_DOKTER_UMUM: umum,
            **{field: sp[kode] for kode, field in katalog.FIELD_JUMLAH_SPESIALIS.items()}}


def konfirmasi(kredensial, *, oleh=None):
    """Konfirmasi rekap: jumlah dokter umum dan 17 spesialis diisi dari baris rekap (masih dapat diubah admin).

    Formulir Pratama: butir Dokter umum dan Dokter spesialis diisi (apps/pratama/dokumen.py); mengembalikan FormulirPratama.
    """
    _pastikan_bisa_diedit(kredensial)
    if _pratama(kredensial):
        from apps.pratama.dokumen import konfirmasi_rekap

        return konfirmasi_rekap(kredensial, oleh=oleh)
    _pastikan_alur_jumlah(kredensial)
    with transaction.atomic():
        aspek_sdm(kredensial)
        aspek = AspekSDM.objects.select_for_update().get(kredensial=kredensial)
        baris = baris_rekap(kredensial)
        masalah = masalah_rekap(baris)
        if masalah:
            raise SDMTidakValid({"__all__": masalah})
        for nama, nilai in hitung_jumlah(baris).items():
            setattr(aspek, nama, nilai)
        aspek.rekap_dikonfirmasi_pada = timezone.now()
        aspek.rekap_dikonfirmasi_oleh = oleh
        _kosongkan_nilai(aspek)  # jumlah dokter berubah: Nilai Aspek (a) dihitung ulang saat Simpan
        aspek.save()
        kredensial_services.tandai_data_berubah(kredensial)
    return aspek


def status_rekap(kredensial, aspek=None, baris=None):
    """(ada_baris, dikonfirmasi) untuk syarat Simpan & Lanjutkan Aspek SDM."""
    aspek = aspek or AspekSDM.objects.filter(kredensial=kredensial).first()
    ada = bool(baris) if baris is not None else DokterRekapSIP.objects.filter(kredensial=kredensial).exists()
    return ada, bool(aspek and aspek.rekap_dikonfirmasi_pada)


def evaluasi_legalitas(kredensial, *, tanggal_acuan=None):
    """Ringkasan rekap untuk butir SIP Aspek Legalitas: hanya rekap yang DIKONFIRMASI dapat menjadi dasar jawaban Ya."""
    acuan = tanggal_acuan or timezone.localdate()
    baris = list(DokterRekapSIP.objects.filter(kredensial=kredensial).only("berlaku_sampai"))
    berlaku = sum(1 for b in baris if b.berlaku_sampai and b.berlaku_sampai >= acuan)
    kedaluwarsa = sum(1 for b in baris if b.berlaku_sampai and b.berlaku_sampai < acuan)
    return {
        "dikonfirmasi": bool(baris and dikonfirmasi_pada(kredensial)),
        "jumlah": len(baris),
        "berlaku": berlaku,
        "kedaluwarsa": kedaluwarsa,
        "tanpa_tanggal": len(baris) - berlaku - kedaluwarsa,
    }


# ---------------------------------------------------------------------------
# Import Template Excel Rekap SIP Dokter
# ---------------------------------------------------------------------------


class PerluPilihanImpor(SDMError):
    """Tabel rekap sudah berisi: petugas wajib memilih tambah atau ganti sebelum ada yang disimpan."""


class SudahDiimpor(SDMError):
    """File yang sama persis sudah menjadi sumber baris rekap saat ini (cegah import ganda)."""


def impor_excel(kredensial, berkas, *, mode=None, oleh=None, tanggal_acuan=None):
    """Import Template Excel Rekap SIP Dokter ke tabel rekap.

    Urutan: periksa keamanan file -> baca & validasi SELURUH baris (galat = tidak ada yang disimpan) -> dalam satu
    transaksi (kredensial dikunci): tolak import ganda, wajibkan `mode` bila tabel sudah berisi, upload file sebagai
    Dokumen REKAP_SIP_DOKTER (lampiran), lalu tambah atau ganti baris. Kegagalan di tengah membatalkan seluruh perubahan
    (file yang terlanjur ditulis ke storage dihapus). Mengembalikan (dokumen, [BarisExcel], ringkasan).
    """
    _pastikan_bisa_diedit(kredensial)
    _pastikan_alur_rekap(kredensial)
    excel_rekap.periksa_keamanan(berkas)
    data = excel_rekap.baca(berkas, tanggal_acuan=tanggal_acuan)
    sha = dokumen_services.sha256_berkas(berkas)
    dokumen = None
    try:
        with transaction.atomic():
            Kredensial.objects.select_for_update().filter(pk=kredensial.pk).first()  # serialisasi import bersamaan
            ada = list(DokterRekapSIP.objects.filter(kredensial=kredensial).select_related("dokumen"))
            if any(b.sumber == SumberRekap.EXCEL and b.dokumen_id and b.dokumen.sha256 == sha for b in ada):
                raise SudahDiimpor("File Excel yang sama sudah diimpor ke tabel rekap ini. Tidak ada perubahan.")
            if ada and mode not in (MODE_TAMBAH, MODE_GANTI):
                raise PerluPilihanImpor(
                    f"Tabel Rekap SIP Dokter sudah berisi {len(ada)} baris. Pilih \"Tambahkan ke baris yang ada\" atau "
                    "\"Ganti seluruh baris\" lalu upload lagi. Belum ada data yang diubah."
                )
            if ada and mode == MODE_TAMBAH:
                nomor_ada = {excel_rekap.kunci_nomor_sip(b.nomor_sip): b for b in ada if b.nomor_sip.strip()}
                bentrok = [f"Baris {d.baris}: Nomor SIP sudah ada di tabel rekap "
                           f"({nomor_ada[d.kunci_nomor].nama or 'tanpa nama'})."
                           for d in data if d.kunci_nomor in nomor_ada]
                if bentrok:
                    raise excel_rekap.ImporExcelTidakValid(bentrok)
            dokumen = dokumen_services.upload_dokumen(
                kredensial=kredensial, jenis=JenisDokumen.REKAP_SIP_DOKTER, berkas=berkas, oleh=oleh
            )
            if mode == MODE_GANTI:
                DokterRekapSIP.objects.filter(kredensial=kredensial).delete()
            DokterRekapSIP.objects.bulk_create(
                (DokterRekapSIP(kredensial=kredensial, dokumen=dokumen, sumber=SumberRekap.EXCEL, diubah_oleh=oleh,
                                **d.data_model()) for d in data),
                batch_size=500,
            )
            _reset_konfirmasi(kredensial)
            kredensial_services.tandai_data_berubah(kredensial)
    except BaseException:
        if dokumen is not None:  # baris Dokumen ikut dibatalkan transaksi; file di storage jangan jadi yatim
            dokumen_services.hapus_file_yatim(dokumen.file.name)
        raise
    logger.info("Import Excel Rekap SIP kredensial %s: %d baris (mode %s).", kredensial.pk, len(data), mode or "baru")
    return dokumen, data, excel_rekap.ringkasan(baris_rekap(kredensial), tanggal_acuan=tanggal_acuan)
