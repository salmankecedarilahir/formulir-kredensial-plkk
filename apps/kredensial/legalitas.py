"""Aturan bisnis Aspek Legalitas (dipakai form, service, view, dan stepper).

Butir 1 (Surat Izin Operasional) dan 2 (SIP) hanya boleh dijawab YA bila
didukung dokumen current yang SUDAH DIVERIFIKASI admin dan masih berlaku pada
tanggal hari ini. Upload file saja, atau hasil OCR yang belum dikonfirmasi,
tidak pernah cukup. Butir 3-8 murni keputusan admin (tidak diisi otomatis dari
Identitas).

Dokumen tanpa tanggal berakhir yang dapat dipastikan tidak pernah dianggap
berlaku (tidak ada "berlaku tanpa batas waktu"); durasi yang terdeteksi
(mis. "5 tahun") tidak pernah dihitung menjadi tanggal berakhir; hanya nilai final yang
dikonfirmasi admin yang dipakai.

Aturan khusus (berlaku juga untuk Simpan Draft): bila Izin Operasional current
terverifikasi dengan tanggal berakhir < hari ini (EXPIRED), atau SEMUA SIP current
sudah terverifikasi kedaluwarsa, jawaban YA ditolak (UI menonaktifkan YA, backend
tetap menolak POST yang mengirim YA).

Draft YA tanpa dasar (dokumen belum ada/belum terverifikasi, dan belum diketahui
kedaluwarsa) boleh disimpan sebagai jawaban SEMENTARA. Itu bukan legalitas yang
valid: Simpan & Lanjutkan menolaknya, dan UI menandainya "sementara".
Tanggal berakhir == hari ini masih berlaku sampai akhir hari.
"""

from dataclasses import dataclass, field

from django.db import transaction

from apps.documents.masa_berlaku import StatusBerlaku
from apps.documents.models import Dokumen, JenisDokumen

from . import services as kredensial_services
from .models import AspekLegalitas, JawabanLegalitas

BUTIR_IZIN = "izin_operasional"
BUTIR_SIP = "surat_izin_praktik"
BUTIR_NPWP = "npwp"
BUTIR_BPJS = "peserta_bpjs_ketenagakerjaan"
JENIS_DOKUMEN_BUTIR = {BUTIR_IZIN: JenisDokumen.IZIN_OPERASIONAL, BUTIR_SIP: JenisDokumen.SIP}
# Butir 3 (NPWP) dan 4 (BPJS Ketenagakerjaan): jawaban Ya wajib disertai file bukti (upload saja, tanpa OCR).
JENIS_BUKTI_BUTIR = {BUTIR_NPWP: JenisDokumen.NPWP, BUTIR_BPJS: JenisDokumen.BPJS_KETENAGAKERJAAN}
# Butir 6 (jenis rumah sakit umum/khusus): jawaban Ya menampilkan upload Panduan Praktik Klinis sebagai lampiran bukti
# (tanpa OCR). Berbeda dengan NPWP/BPJS, file TIDAK menjadi syarat jawaban Ya (tidak memengaruhi validasi maupun skor);
# pilihan Tidak hanya menyembunyikan kolom upload, dokumen yang sudah tersimpan tidak dihapus.
BUTIR_JENIS_RS = "jenis_rumah_sakit_umum_atau_khusus"
JENIS_LAMPIRAN_BUTIR = {BUTIR_JENIS_RS: JenisDokumen.PANDUAN_PRAKTIK_KLINIS}
DOKUMEN_YA = {
    BUTIR_IZIN: "Surat Izin Operasional",
    BUTIR_SIP: "minimal satu SIP",
    BUTIR_NPWP: "file NPWP",
    BUTIR_BPJS: "file sertifikat kepesertaan BPJS Ketenagakerjaan",
}

PESAN_WAJIB = "Pilih Ya atau Tidak."


class LegalitasTidakValid(Exception):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(f"{k}: {' '.join(v)}" for k, v in errors.items()))


@dataclass
class EvaluasiDokumen:
    """Apakah dokumen current dapat menjadi dasar jawaban YA untuk satu butir."""

    dasar_ya: bool
    pesan: str = ""
    ya_dilarang: bool = False  # YA ditolak bahkan saat Simpan Draft (izin / semua SIP verified expired)
    dokumen: list = field(default_factory=list)


def dokumen_current(kredensial, jenis):
    return list(
        Dokumen.objects.filter(kredensial=kredensial, jenis=jenis, is_current=True)
        .select_related("diupload_oleh")
        .prefetch_related("verifikasi", "hasil_ekstraksi")
        .order_by("diupload_pada", "pk")
    )


def _tgl(tanggal):
    return tanggal.strftime("%d-%m-%Y")


def evaluasi_izin_operasional(kredensial, *, tanggal_acuan=None, dokumen=None):
    daftar = dokumen if dokumen is not None else dokumen_current(kredensial, JenisDokumen.IZIN_OPERASIONAL)
    if not daftar:
        return EvaluasiDokumen(False, "Belum ada dokumen Surat Izin Operasional yang diupload.")
    izin = daftar[0]
    if not izin.terverifikasi:
        return EvaluasiDokumen(
            False, "Dokumen Surat Izin Operasional belum dikonfirmasi admin (hasil OCR belum diverifikasi).", dokumen=daftar
        )
    status = izin.status_berlaku(tanggal_acuan)
    berakhir = izin.verifikasi_terakhir.tanggal_berakhir
    if status == StatusBerlaku.EXPIRED:
        return EvaluasiDokumen(
            False,
            f"Surat Izin Operasional sudah kedaluwarsa (berlaku sampai {_tgl(berakhir)}). "
            "Jawaban wajib Tidak; opsi Ya tidak dapat digunakan.",
            ya_dilarang=True,
            dokumen=daftar,
        )
    if status != StatusBerlaku.BERLAKU:
        return EvaluasiDokumen(False, "Tanggal berakhir Surat Izin Operasional belum dikonfirmasi.", dokumen=daftar)
    return EvaluasiDokumen(True, f"Berlaku sampai {_tgl(berakhir)}.", dokumen=daftar)


def memakai_rekap_sip(kredensial):
    """True bila SIP dinilai lewat Rekap SIP Dokter (alur SDM input jumlah, dan selalu untuk Formulir Pratama); alur
    daftar dokter lama: per dokumen."""
    from apps.faskes.klasifikasi import FORMULIR_PRATAMA
    from apps.sdm.models import AspekSDM

    if kredensial.jenis_formulir == FORMULIR_PRATAMA:
        return True
    aspek = AspekSDM.objects.filter(kredensial=kredensial).first()
    return aspek is None or not aspek.memakai_daftar_dokter


def evaluasi_sip(kredensial, *, tanggal_acuan=None, dokumen=None):
    """SIP: minimal satu SIP terverifikasi dan berlaku (per dokumen, alur lama), atau Rekap SIP Dokter yang sudah
    dikonfirmasi admin dengan minimal satu SIP yang masih berlaku (SIP gabungan dibaca per halaman, alur baru)."""
    daftar = dokumen if dokumen is not None else dokumen_current(kredensial, JenisDokumen.SIP)
    lama = _evaluasi_sip_per_dokumen(daftar, tanggal_acuan)
    if lama.dasar_ya or not memakai_rekap_sip(kredensial):
        return lama
    from apps.sdm.rekap import evaluasi_legalitas

    rekap = evaluasi_legalitas(kredensial, tanggal_acuan=tanggal_acuan)
    if not daftar and not rekap["jumlah"]:
        return EvaluasiDokumen(False, "Belum ada dokumen SIP yang diupload.")
    if not rekap["dikonfirmasi"]:
        return EvaluasiDokumen(
            False, "Rekap SIP Dokter belum dikonfirmasi. Periksa dan konfirmasi rekap pada Aspek SDM.", dokumen=daftar
        )
    if rekap["berlaku"]:
        return EvaluasiDokumen(True, f"Rekap SIP Dokter dikonfirmasi: {rekap['berlaku']} SIP masih berlaku.", dokumen=daftar)
    if rekap["kedaluwarsa"] and not rekap["tanpa_tanggal"]:
        return EvaluasiDokumen(
            False,
            "Semua SIP pada Rekap SIP Dokter sudah kedaluwarsa. Jawaban wajib Tidak; opsi Ya tidak dapat digunakan.",
            ya_dilarang=True,
            dokumen=daftar,
        )
    return EvaluasiDokumen(
        False, "Belum ada SIP pada Rekap SIP Dokter dengan tanggal berlaku sampai yang masih berlaku.", dokumen=daftar
    )


def _evaluasi_sip_per_dokumen(daftar, tanggal_acuan):
    if not daftar:
        return EvaluasiDokumen(False, "Belum ada dokumen SIP yang diupload.")
    status = [(sip, sip.status_berlaku(tanggal_acuan)) for sip in daftar if sip.terverifikasi]
    berlaku = [sip for sip, s in status if s == StatusBerlaku.BERLAKU]
    if berlaku:
        return EvaluasiDokumen(True, f"{len(berlaku)} SIP terverifikasi dan masih berlaku.", dokumen=daftar)
    if not status:
        return EvaluasiDokumen(
            False, "Belum ada SIP yang dikonfirmasi admin (Nomor SIP dan tanggal berakhir belum diisi dan dikonfirmasi).",
            dokumen=daftar,
        )
    if all(s == StatusBerlaku.EXPIRED for _, s in status) and len(status) == len(daftar):
        return EvaluasiDokumen(
            False,
            "Semua SIP sudah terverifikasi kedaluwarsa. Jawaban wajib Tidak; opsi Ya tidak dapat digunakan "
            "(unggah SIP yang masih berlaku bila ada).",
            ya_dilarang=True,
            dokumen=daftar,
        )
    return EvaluasiDokumen(
        False,
        "Belum ada SIP yang terverifikasi dengan tanggal berakhir yang dapat dipastikan dan masih berlaku.",
        dokumen=daftar,
    )


def evaluasi_bukti(kredensial, jenis, *, dokumen=None):
    """NPWP / BPJS Ketenagakerjaan: cukup ada file current (tanpa OCR dan tanpa konfirmasi field)."""
    daftar = dokumen if dokumen is not None else dokumen_current(kredensial, jenis)
    if not daftar:
        return EvaluasiDokumen(False, f"Belum ada file {JenisDokumen(jenis).label} yang diupload.")
    return EvaluasiDokumen(True, "File sudah diupload.", dokumen=daftar)


def evaluasi_dokumen(kredensial, *, tanggal_acuan=None):
    return {
        BUTIR_IZIN: evaluasi_izin_operasional(kredensial, tanggal_acuan=tanggal_acuan),
        BUTIR_SIP: evaluasi_sip(kredensial, tanggal_acuan=tanggal_acuan),
        **{nama: evaluasi_bukti(kredensial, jenis) for nama, jenis in JENIS_BUKTI_BUTIR.items()},
    }


def validasi_jawaban(jawaban, kredensial, *, lengkap, tanggal_acuan=None, evaluasi=None):
    """Validasi 8 jawaban terhadap aturan legalitas. Kembalikan {field: [pesan]} (kosong = valid).

    `lengkap=False` (Simpan Draft): boleh belum dijawab / belum ada dokumen /
    belum terverifikasi, tetapi YA tetap ditolak untuk izin yang sudah expired.
    `lengkap=True` (Simpan & Lanjutkan): ke-8 butir wajib YA/TIDAK dan YA pada
    butir 1-2 wajib didukung dokumen terverifikasi yang masih berlaku.
    """
    evaluasi = evaluasi or evaluasi_dokumen(kredensial, tanggal_acuan=tanggal_acuan)
    errors = {}
    for nama in AspekLegalitas.ITEM:
        nilai = jawaban.get(nama) or JawabanLegalitas.BELUM_DIJAWAB
        if nilai not in JawabanLegalitas.values:
            errors[nama] = ["Pilihan tidak valid."]
        elif lengkap and nilai == JawabanLegalitas.BELUM_DIJAWAB:
            errors[nama] = [PESAN_WAJIB]

    for nama, hasil in evaluasi.items():
        if jawaban.get(nama) != JawabanLegalitas.YA or nama in errors:
            continue
        pesan = pesan_jawaban_ya(hasil, DOKUMEN_YA[nama], bukti=nama in JENIS_BUKTI_BUTIR, lengkap=lengkap)
        if pesan:
            errors[nama] = pesan
    return errors


def pesan_jawaban_ya(hasil, dokumen_ya, *, bukti, lengkap):
    """[pesan] bila jawaban Ya tidak didukung `hasil` (EvaluasiDokumen), atau [] bila boleh disimpan.

    Ya yang dilarang (dokumen terverifikasi kedaluwarsa) selalu ditolak; Ya tanpa dasar hanya ditolak saat `lengkap`.
    `bukti` = cukup file tanpa konfirmasi (NPWP, BPJS Ketenagakerjaan). Dipakai juga Formulir Pratama.
    """
    if hasil.ya_dilarang:
        return [hasil.pesan]
    if not lengkap or hasil.dasar_ya:
        return []
    if bukti:
        return [f"Jawaban Ya memerlukan {dokumen_ya}. Upload filenya atau pilih Tidak."]
    return [f"Jawaban Ya memerlukan {dokumen_ya} yang sudah dikonfirmasi admin dan masih berlaku. {hasil.pesan}"]


def legalitas_lengkap(kredensial, *, tanggal_acuan=None):
    """True bila ke-8 butir terjawab dan lolos aturan pada tanggal acuan (default hari ini)."""
    aspek = getattr(kredensial, "aspek_legalitas", None)
    if aspek is None:
        return False
    return not validasi_jawaban(aspek.jawaban(), kredensial, lengkap=True, tanggal_acuan=tanggal_acuan)


def masalah_jawaban_tersimpan(kredensial, *, tanggal_acuan=None, evaluasi=None):
    """Jawaban YA tersimpan yang kini tidak lagi didukung dokumen (mis. izin kedaluwarsa karena waktu berjalan)."""
    aspek = getattr(kredensial, "aspek_legalitas", None)
    if aspek is None:
        return {}
    errors = validasi_jawaban(
        aspek.jawaban(), kredensial, lengkap=True, tanggal_acuan=tanggal_acuan, evaluasi=evaluasi
    )
    return {nama: pesan for nama, pesan in errors.items() if getattr(aspek, nama) == JawabanLegalitas.YA}


def simpan_legalitas(kredensial, jawaban, *, oleh, lengkap, tanggal_acuan=None):
    """Simpan 8 jawaban setelah divalidasi ulang di layer aturan (tidak bergantung pada form/UI).

    Tidak menaikkan status (DRAFT -> IN_PROGRESS tetap milik tahap Identitas); jawaban yang benar-benar berubah pada
    kredensial yang sudah punya dokumen akhir mengembalikan status ke IN_PROGRESS (tandai_data_berubah).
    """
    if not kredensial.formulir_bisa_diedit:
        raise LegalitasTidakValid({"__all__": [f"Kredensial berstatus {kredensial.get_status_display()}."]})
    errors = validasi_jawaban(jawaban, kredensial, lengkap=lengkap, tanggal_acuan=tanggal_acuan)
    if errors:
        raise LegalitasTidakValid(errors)
    with transaction.atomic():
        aspek, _ = AspekLegalitas.objects.get_or_create(kredensial=kredensial)
        sebelum = aspek.jawaban()
        for nama in AspekLegalitas.ITEM:
            setattr(aspek, nama, jawaban.get(nama) or JawabanLegalitas.BELUM_DIJAWAB)
        aspek.diperbarui_oleh = oleh
        aspek.save()
        if sebelum != aspek.jawaban():
            kredensial_services.tandai_data_berubah(kredensial)
    return aspek
