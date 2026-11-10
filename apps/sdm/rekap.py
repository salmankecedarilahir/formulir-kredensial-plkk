"""Rekap SIP Dokter (alur input jumlah Aspek SDM).

    baca_sip(dokumen)             SIP dari Aspek Legalitas (satu PDF boleh berisi banyak SIP, satu SIP per halaman)
                                  dibaca per halaman, bertahap sesuai batas waktu server -> HasilEkstraksi append-only
                                  + satu baris rekap per halaman yang memuat nama dokter / nomor SIP
    info_baca(dokumen)            kemajuan baca: total halaman, sudah dibaca, terbaca, halaman tanpa data
    simpan_baris(...)             koreksi / tambah / hapus baris oleh admin
    impor_excel(...)              file Excel rekap milik faskes menggantikan seluruh baris
    konfirmasi(...)               baris lengkap -> jumlah dokter umum + 17 spesialis mengisi AspekSDM
                                  (Formulir Pratama: butir Dokter umum dan Dokter spesialis, lihat apps/pratama/dokumen.py)
    evaluasi_legalitas(...)       dasar jawaban Ya butir SIP (Aspek Legalitas) dari rekap yang dikonfirmasi

Hasil baca otomatis hanya usulan: rekap baru dipakai (jumlah dokter, legalitas SIP) setelah dikonfirmasi admin.
Setiap perubahan baris mengosongkan konfirmasi. Teks dokumen tidak pernah ditulis ke log. Status konfirmasi disimpan di
AspekSDM (RS) atau FormulirPratama (Klinik, Puskesmas, Balai Pengobatan, Praktik Dokter Bersama).
"""

import logging
import time
from collections import Counter
from datetime import date, datetime

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.documents import services as dokumen_services
from apps.documents.models import HasilEkstraksi, JenisDokumen, MetodeEkstraksi, StatusEkstraksi, StatusProses
from apps.faskes.klasifikasi import FORMULIR_PRATAMA
from apps.kredensial import services as kredensial_services
from apps.ocr import parsers
from apps.ocr.engines import EkstraksiGagal, EngineTidakTersedia
from apps.ocr.parser_daftar_dokter import klasifikasi_dokter
from apps.ocr.pipeline import (
    METODE_OCR_LOKAL,
    HasilHalaman,
    HasilPerHalaman,
    bersihkan_nul,
    jumlah_halaman_file,
    teks_usable,
)

from . import katalog
from .models import AspekSDM, DokterRekapSIP, SumberRekap
from .services import SDMError, SDMTidakValid, _kosongkan_nilai, _pastikan_alur_jumlah, _pastikan_bisa_diedit, aspek_sdm

logger = logging.getLogger(__name__)

PARSER_HALAMAN = "sip_halaman/v1"
MAKS_BARIS_EXCEL = 2000
PESAN_TANPA_DATA = "Nama dokter dan nomor SIP tidak ditemukan pada halaman ini."
PESAN_TIDAK_TERBACA = "Teks halaman tidak terbaca."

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


def batas_batch_detik():
    """Lama baca satu batch: batas OCR server (Vercel) atau 25 detik agar kemajuan baca tampil bertahap."""
    return settings.OCR_BATAS_WAKTU_TOTAL_DETIK or 25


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


# ---------------------------------------------------------------------------
# Baca SIP per halaman
# ---------------------------------------------------------------------------


def info_baca(dokumen):
    """Kemajuan baca per halaman satu dokumen SIP (dari HasilEkstraksi ber-parser PARSER_HALAMAN)."""
    total, per_halaman, pesan = None, {}, ""
    for hasil in sorted((h for h in dokumen.hasil_ekstraksi.all() if h.parser == PARSER_HALAMAN), key=lambda h: h.pk):
        data = hasil.field_terparsing if isinstance(hasil.field_terparsing, dict) else {}
        total = data.get("total") or total
        for item in data.get("halaman") or []:
            per_halaman[int(item["nomor"])] = item
        pesan = hasil.pesan
    gagal = sorted(n for n, item in per_halaman.items() if not item.get("ada_data"))
    sisa = max(0, total - len(per_halaman)) if total else None
    return {
        "total": total,
        "dibaca": len(per_halaman),
        "terbaca": len(per_halaman) - len(gagal),
        "halaman_gagal": gagal,
        "sisa": sisa,
        "selesai": bool(total) and sisa == 0,
        "dimulai": bool(per_halaman) or total is not None,
        "pesan": pesan,
        "dicoba": set(per_halaman),
    }


def _tanggal(iso):
    try:
        return date.fromisoformat(iso) if iso else None
    except (TypeError, ValueError):
        return None


def _baris_dari_teks(kredensial, dokumen, nomor, teks, *, oleh):
    """(item ringkasan halaman, DokterRekapSIP atau None) dari teks satu halaman SIP."""
    sip = parsers.parse_sip(teks)
    nama, nomor_sip = (sip.get("nama_dokter") or "")[:200], (sip.get("nomor") or "")[:150]
    item = {"nomor": nomor, "ada_data": bool(nama or nomor_sip), "nama": nama, "nomor_sip": nomor_sip,
            "berlaku_sampai": sip.get("tanggal_berakhir")}
    if not item["ada_data"]:
        return {**item, "pesan": PESAN_TANPA_DATA}, None
    klas = klasifikasi_dokter(nama) if nama else {"kategori": katalog.BELUM_TERKLASIFIKASI, "spesialisasi": "",
                                                  "spesialisasi_lainnya": "", "catatan": []}
    baris = DokterRekapSIP(
        kredensial=kredensial,
        dokumen=dokumen,
        halaman=nomor,
        sumber=SumberRekap.SIP,
        nama=nama,
        nomor_sip=nomor_sip,
        berlaku_sampai=_tanggal(sip.get("tanggal_berakhir")),
        kategori=klas["kategori"],
        spesialisasi=klas["spesialisasi"],
        spesialisasi_lainnya=klas["spesialisasi_lainnya"][:100],
        catatan=[str(c) for c in (*sip.get("catatan", []), *klas["catatan"])][:10],
        diubah_oleh=oleh,
    )
    return item, baris


def _baca_halaman(ekstraktor, path, tipe_file, target):
    """HasilPerHalaman untuk halaman `target`. Adapter yang hanya punya `ekstrak()` (antarmuka minimal OCR_EKSTRAKTOR)
    membaca seluruh dokumen sebagai halaman pertama; halaman lain dicatat tidak terbaca."""
    if hasattr(ekstraktor, "ekstrak_per_halaman"):
        return ekstraktor.ekstrak_per_halaman(path, tipe_file, target, batas_waktu=batas_batch_detik())
    try:
        mentah = ekstraktor.ekstrak(path, tipe_file)
    except (EngineTidakTersedia, EkstraksiGagal) as exc:
        return HasilPerHalaman([HasilHalaman(n, "", METODE_OCR_LOKAL, pesan=str(exc)) for n in target], "")
    return HasilPerHalaman(
        [HasilHalaman(n, mentah.teks if i == 0 else "", mentah.metode) for i, n in enumerate(target)], mentah.engine
    )


def _reset_konfirmasi(kredensial):
    from apps.pratama.models import FormulirPratama

    for model in (AspekSDM, FormulirPratama):
        model.objects.filter(kredensial=kredensial, rekap_dikonfirmasi_pada__isnull=False).update(
            rekap_dikonfirmasi_pada=None, rekap_dikonfirmasi_oleh=None
        )


def baca_sip(dokumen, *, oleh=None, ulang_gagal=False, ekstraktor=None):
    """Baca batch halaman berikutnya (atau halaman tanpa data bila `ulang_gagal`) dari satu SIP current.

    Mengembalikan HasilEkstraksi baru, atau None bila tidak ada halaman yang perlu dibaca. Halaman yang memuat nama
    dokter atau nomor SIP menjadi baris rekap (sumber SIP). Kegagalan engine tidak menghapus dokumen: dicatat sebagai
    HasilEkstraksi GAGAL dengan pesan, dan baris dapat ditambah manual.
    """
    kredensial = dokumen.kredensial
    _pastikan_bisa_diedit(kredensial)
    if dokumen.jenis != JenisDokumen.SIP or not dokumen.is_current:
        raise SDMError("Dokumen ini bukan SIP yang berlaku.")
    info = info_baca(dokumen)
    mulai = time.monotonic()
    total, halaman = info["total"], []
    try:
        ekstraktor = ekstraktor or dokumen_services.buat_ekstraktor(JenisDokumen.SIP)
        with dokumen_services.berkas_lokal(dokumen.file) as path:
            total = total or jumlah_halaman_file(path, dokumen.tipe_file)
            target = info["halaman_gagal"] if ulang_gagal else [n for n in range(1, total + 1) if n not in info["dicoba"]]
            if not target:
                return None
            hasil_baca = _baca_halaman(ekstraktor, path, dokumen.tipe_file, target)
            halaman, engine = hasil_baca.halaman, hasil_baca.engine
    except (EkstraksiGagal, EngineTidakTersedia, FileNotFoundError, OSError) as exc:
        pesan = dokumen_services.PESAN_FILE_TIDAK_ADA if isinstance(exc, FileNotFoundError) else (
            f"{dokumen_services.JUDUL_EKSTRAKSI_GAGAL} {exc}"
        )
        logger.warning("Baca SIP per halaman dokumen %s gagal: %s", dokumen.pk, type(exc).__name__)
        return HasilEkstraksi.objects.create(
            dokumen=dokumen, status=StatusEkstraksi.GAGAL, metode=MetodeEkstraksi.TIDAK_ADA, parser=PARSER_HALAMAN,
            field_terparsing={"total": total, "halaman": []}, pesan=pesan,
            durasi_ms=int((time.monotonic() - mulai) * 1000),
        )

    ringkasan, baris_baru, potongan_teks, metode = [], [], [], set()
    for h in halaman:
        teks = bersihkan_nul(h.teks)
        metode.add(h.metode)
        if teks_usable(teks, 1):
            item, baris = _baris_dari_teks(kredensial, dokumen, h.nomor, teks, oleh=oleh)
            potongan_teks.append(f"[Halaman {h.nomor}]\n{teks}")
            if baris is not None:
                baris_baru.append(baris)
        else:
            item = {"nomor": h.nomor, "ada_data": False, "pesan": h.pesan or PESAN_TIDAK_TERBACA}
        item["metode"] = h.metode
        ringkasan.append(item)

    ada_teks = bool(potongan_teks)
    pesan_engine = next((h.pesan for h in halaman if h.pesan), "")
    with transaction.atomic():
        if ulang_gagal:  # halaman yang dibaca ulang tidak boleh menggandakan baris yang sudah ada
            sudah = set(DokterRekapSIP.objects.filter(dokumen=dokumen).values_list("halaman", flat=True))
            baris_baru = [b for b in baris_baru if b.halaman not in sudah]
        hasil = HasilEkstraksi.objects.create(
            dokumen=dokumen,
            status=StatusEkstraksi.BERHASIL if ada_teks else StatusEkstraksi.GAGAL,
            metode=(METODE_OCR_LOKAL if METODE_OCR_LOKAL in metode else MetodeEkstraksi.TEXT_LAYER_PDF)
            if ada_teks else MetodeEkstraksi.TIDAK_ADA,
            engine=(engine or "")[:100],
            teks_mentah="\n\n".join(potongan_teks),
            confidence=None,
            jumlah_halaman=len(halaman),
            parser=PARSER_HALAMAN,
            field_terparsing={"total": total, "halaman": ringkasan},
            pesan="" if ada_teks else (pesan_engine or PESAN_TIDAK_TERBACA),
            durasi_ms=int((time.monotonic() - mulai) * 1000),
        )
        DokterRekapSIP.objects.bulk_create(baris_baru)
        sisa = total - len(info["dicoba"] | {h.nomor for h in halaman})
        if sisa <= 0:
            dokumen.status_proses = StatusProses.EXTRACTED if (info["terbaca"] or ada_teks) else StatusProses.FAILED
            dokumen.save(update_fields=["status_proses", "updated_at"])
        if baris_baru:
            _reset_konfirmasi(kredensial)
            kredensial_services.tandai_data_berubah(kredensial)
    logger.info(
        "Baca SIP dokumen %s: %d halaman (%d baris baru), sisa %d, durasi %sms.",
        dokumen.pk, len(halaman), len(baris_baru), max(sisa, 0), hasil.durasi_ms,
    )
    return hasil


def hapus_baris_dokumen(dokumen):
    """Baris hasil baca SIP dari dokumen yang digantikan upload ulang (baris manual/Excel tidak disentuh)."""
    jumlah, _ = DokterRekapSIP.objects.filter(dokumen=dokumen, sumber=SumberRekap.SIP).delete()
    if jumlah:
        _reset_konfirmasi(dokumen.kredensial)
    return jumlah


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
        return ["Rekap SIP Dokter masih kosong. Upload SIP pada Aspek Legalitas, upload file rekap, atau tambah baris."]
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
# File Excel rekap milik faskes
# ---------------------------------------------------------------------------


def _judul(nilai):
    return " ".join(str(nilai or "").lower().replace("_", " ").split())


def _peta_kolom(judul):
    """{indeks kolom: field} dari baris judul. Kolom "No" (nomor urut) dan nama faskes diabaikan."""
    peta = {}
    for indeks, teks in enumerate(judul):
        if not teks or teks in ("no", "no.", "nomor urut", "#"):
            continue
        if any(k in teks for k in ("berlaku", "expired", "kadaluarsa", "kedaluwarsa", "berakhir", "akhir")):
            field = "berlaku_sampai"
        elif "sip" in teks or teks.startswith(("no ", "no.", "nomor")):
            field = "nomor_sip"
        elif "nama" in teks and not any(k in teks for k in ("faskes", "rumah sakit", "klinik", "instansi")):
            field = "nama"
        elif any(k in teks for k in ("spesialis", "jenis", "kategori", "keterangan", "gelar", "kualifikasi", "profesi",
                                     "poli", "bidang")):
            field = "jenis"
        else:
            continue
        if field not in peta.values():
            peta[indeks] = field
    return peta


def _teks_sel(nilai):
    if nilai is None:
        return ""
    if isinstance(nilai, float) and nilai.is_integer():
        nilai = int(nilai)
    return " ".join(str(nilai).split())


def _tanggal_sel(nilai):
    if isinstance(nilai, datetime):
        return nilai.date()
    if isinstance(nilai, date):
        return nilai
    return parsers.parse_tanggal(_teks_sel(nilai)) if nilai not in (None, "") else None


def baca_excel(berkas):
    """[data baris] dari sheet pertama file Excel rekap. SDMError dengan pesan jelas bila tabel tidak dikenali.

    Baris judul dicari pada 15 baris pertama (harus ada kolom "Nama"); kolom lain dikenali dari judulnya: nomor SIP,
    masa berlaku / berlaku sampai, dan jenis/spesialisasi/keterangan (dipakai menyarankan jenis dokter).
    """
    from openpyxl import load_workbook

    berkas.seek(0)
    try:
        workbook = load_workbook(berkas, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl melempar berbagai galat untuk file rusak
        raise SDMError("File Excel tidak dapat dibaca. Simpan ulang sebagai .xlsx lalu upload lagi.") from exc
    try:
        sheet = workbook.worksheets[0]
        baris_iter = sheet.iter_rows(values_only=True)
        peta = None
        for _, baris in zip(range(15), baris_iter):
            calon = _peta_kolom([_judul(v) for v in baris or ()])
            if "nama" in calon.values():
                peta = calon
                break
        if peta is None:
            raise SDMError("Kolom \"Nama\" tidak ditemukan pada baris judul file Excel. Pastikan tabel memiliki judul "
                           "kolom seperti Nama Dokter, Nomor SIP, Berlaku Sampai, dan Spesialisasi.")
        hasil = []
        for baris in baris_iter:
            sel = {field: (baris[i] if baris and i < len(baris) else None) for i, field in peta.items()}
            nama, nomor = _teks_sel(sel.get("nama"))[:200], _teks_sel(sel.get("nomor_sip"))[:150]
            if not nama and not nomor:
                continue
            if len(hasil) >= MAKS_BARIS_EXCEL:
                raise SDMError(f"File Excel berisi lebih dari {MAKS_BARIS_EXCEL} dokter; pisahkan atau periksa isinya.")
            jenis = _teks_sel(sel.get("jenis"))
            klas = klasifikasi_dokter(nama, jenis) if nama else {
                "kategori": katalog.BELUM_TERKLASIFIKASI, "spesialisasi": "", "spesialisasi_lainnya": "", "catatan": []}
            hasil.append({
                "nama": nama,
                "nomor_sip": nomor,
                "berlaku_sampai": _tanggal_sel(sel.get("berlaku_sampai")),
                "kategori": klas["kategori"],
                "spesialisasi": klas["spesialisasi"],
                "spesialisasi_lainnya": klas["spesialisasi_lainnya"][:100],
                "catatan": [f"Jenis pada file: {jenis}"[:200]] if jenis else [],
            })
    finally:
        workbook.close()
        berkas.seek(0)
    if not hasil:
        raise SDMError("File Excel tidak berisi baris dokter di bawah baris judul.")
    return hasil


def impor_excel(kredensial, berkas, *, oleh=None):
    """Upload file Excel rekap (Dokumen REKAP_SIP_DOKTER) lalu ganti SELURUH baris rekap dengan isi file.

    File dibaca lebih dulu: tabel yang tidak dikenali ditolak sebelum ada yang disimpan. Mengembalikan
    (dokumen, jumlah baris).
    """
    _pastikan_bisa_diedit(kredensial)
    _pastikan_alur_rekap(kredensial)
    data = baca_excel(berkas)
    dokumen = dokumen_services.upload_dokumen(
        kredensial=kredensial, jenis=JenisDokumen.REKAP_SIP_DOKTER, berkas=berkas, oleh=oleh
    )
    with transaction.atomic():
        DokterRekapSIP.objects.filter(kredensial=kredensial).delete()
        DokterRekapSIP.objects.bulk_create(
            DokterRekapSIP(kredensial=kredensial, dokumen=dokumen, sumber=SumberRekap.EXCEL, diubah_oleh=oleh, **item)
            for item in data
        )
        _reset_konfirmasi(kredensial)
        kredensial_services.tandai_data_berubah(kredensial)
    return dokumen, len(data)
