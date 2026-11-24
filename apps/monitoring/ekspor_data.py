"""Bounded export inventory and read-only traversal of the persisted form schema."""

import hashlib
import json
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from apps.documents.models import Dokumen, EKSTENSI_TIPE_FILE, VerifikasiDokumen
from apps.documents.streaming import ekstensi_tersimpan
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.faskes.models import KantorCabang, Wilayah
from apps.sdm.models import DokterTerverifikasi

from . import ekspor_snapshot, queries
from .models import BagianEksporMonitoring

MIB = 1024 * 1024
MAX_FILE = 24 * MIB
MAX_PDF = 4 * MIB  # one per-Kanwil Export PDF (apps/export_pdf/baca_saja.MAX_PDF)
MAX_JAWABAN = 512 * 1024
MAX_PAYLOAD = 28 * MIB  # includes a reservation for Jawaban.json + escaped HTML per member
MAX_ANGGOTA_BAGIAN = 12
MAX_FILE_BAGIAN = 40
MAX_ANGGOTA = 2_000
MAX_FILE_JOB = 12_000
MAX_BAGIAN = 1_500
# One Kanwil = one ZIP built in the browser. The bundled ZIP writer (fflate) has no ZIP64, so a single archive must stay
# below 4 GiB and 65,535 entries; the per-inventory byte quota (1 GiB) is reached long before that.
MAX_ZIP_KANWIL = 4_000 * MIB
RESERVASI_JAWABAN = 5 * MIB  # 512 KiB current + up to 3 MiB escaped HTML + 1 MiB history + overhead
# Branch offices started operational use at this instant (= 2026-11-10T17:00:00Z). By default the export only includes
# submissions whose own original creation time (`created_at`) is on or after it; older rows are early test data. This is
# an export filter only: monitoring totals, recaps and stored data are not affected.
BATAS_OPERASIONAL = datetime(2026, 11, 11, 0, 0, tzinfo=ZoneInfo("Asia/Jakarta"))

# kind, model, relation to member, display-name field
BERKAS = {
    "dokumen": (Dokumen, "kredensial_id", "nama_file_asli"),
    "formulir": (ExportPDF, "kredensial_id", "nama_file"),
    "ttd": (PDFBertandaTangan, "export__kredensial_id", "nama_file_asli"),
}
BAGIAN_FORM = ("identitas_plkk", "identitas_pemilik", "aspek_legalitas", "aspek_sdm", "aspek_sarpras", "aspek_lainnya", "pratama")
FIELD_ISIAN = {
    "identitasplkk": "alamat kode_pos nomor_telepon email npwp jenis status_kepemilikan nama_dokter_penanggung_jawab "
                    "nomor_telepon_dokter_penanggung_jawab kota_penilaian tanggal_penilaian tim_penilai jabatan_tim kepala_kantor",
    "identitaspemilik": "nama_pemilik_pimpinan nomor_telepon email",
    "aspeklegalitas": "izin_operasional surat_izin_praktik npwp peserta_bpjs_ketenagakerjaan "
                      "dokter_penanggung_jawab_bpjs_ketenagakerjaan jenis_rumah_sakit_umum_atau_khusus "
                      "layanan_rehabilitasi_medik_dasar tenaga_fisioterapis_atau_terapis_okupasi",
    "aspeksdm": "apoteker perawat perawat_rehabilitasi_medik fisioterapis terapis_okupasi dokter_ruang_gawat_darurat "
                 "tenaga_administrasi tenaga_keamanan tenaga_kebersihan sertifikasi_hiperkes sertifikasi_ak3 sertifikasi_acls "
                 "sertifikasi_atls sertifikasi_btls jumlah_dokter_umum jumlah_penyakit_dalam jumlah_bedah jumlah_mata jumlah_tht_kl "
                 "jumlah_saraf jumlah_jantung_pembuluh_darah jumlah_kedokteran_jiwa jumlah_paru jumlah_orthopedi_traumatologi "
                 "jumlah_urologi jumlah_bedah_saraf jumlah_bedah_thorax_kardiak_vaskuler jumlah_bedah_mulut jumlah_anastesi "
                 "jumlah_kedokteran_fisik_rehabilitasi jumlah_radiologi jumlah_gizi_klinik verifikasi_tahap_1_id daftar_final_id "
                 "nilai_aspek_a rincian_nilai daftar_final_dinilai_id dinilai_pada rekap_dikonfirmasi_pada",
    "aspeksarpras": "kepemilikan berada_di_jalan_utama akses_jalan dilewati_kendaraan_umum tempat_parkir sarana_air_bersih genset "
                     "dokumen_sppl ruang_tunggu ruang_pendaftaran ruang_pemeriksaan ruang_gawat_darurat ruang_rawat_jalan "
                     "ruang_rawat_inap ruang_operasi ruang_rawat_intensif ruang_radiologi ruang_laboratorium ruang_apotek_farmasi "
                     "ruang_rehabilitasi_medik ruang_pengelolaan_limbah kamar_jenazah ruang_administrasi_manajemen ruang_rekam_medis "
                     "toilet_pasien kantin ruang_ibadah dispenser_air_mineral pendingin_ruangan tempat_sampah_medis "
                     "tempat_sampah_non_medis televisi koran_majalah sistem_antrian sistem_kepuasan_pelayanan jaringan_internet_wifi "
                     "ambulans instalasi_gas_medik apar homecare telemedicine pendaftaran_antrian_daring nilai_aspek_b rincian_nilai dinilai_pada",
    "aspeklainnya": "standar_pelayanan prosedur_administrasi_pelaporan kesediaan_aplikasi_plkk kesediaan_logo_media_informasi "
                     "nilai_aspek_c rincian_nilai dinilai_pada",
    "formulirpratama": "versi_katalog identitas jawaban selesai revisi rekap_dikonfirmasi_pada",
    "kandidatdokter": "dokumen_id hasil_ekstraksi_id nomor_baris teks_baris sumber nama_ocr kategori_saran spesialisasi_saran "
                      "spesialisasi_lainnya_saran status_aktif_saran gelar_terdeteksi catatan_parser confidence nama kategori "
                      "spesialisasi spesialisasi_lainnya status_aktif status digabung_ke_id dokumen_sip_id diedit_manual field_diubah",
    "dokterrekapsip": "dokumen_id halaman sumber nama nomor_sip berlaku_sampai kategori spesialisasi spesialisasi_lainnya catatan",
    "verifikasidaftardokter": "tahap berdasarkan_id dokumen_sumber ringkasan diverifikasi_pada",
    "dokterterverifikasi": "verifikasi_id kandidat_id dokumen_id hasil_ekstraksi_id nomor_baris sumber nama_ocr kategori_saran "
                           "spesialisasi_saran nama kategori spesialisasi spesialisasi_lainnya status_aktif confidence status_kandidat "
                           "digabung_ke_id diedit_manual field_diubah dokumen_sip_id",
    "dokumen": "jenis nama_file_asli tipe_file ukuran_byte sha256 diupload_pada status_proses status_verifikasi is_current "
               "menggantikan_id diganti_pada",
    "verifikasidokumen": "dokumen_id hasil_ekstraksi_id nomor nama_dokter tanggal_terbit tanggal_mulai_berlaku tanggal_berakhir "
                       "nilai_ekstraksi nilai_info_durasi field_dikoreksi berbeda_dari_ekstraksi diverifikasi_pada",
    "exportpdf": "versi dibuat_pada nilai_a nilai_b nilai_c nilai_berbobot_a nilai_berbobot_b nilai_berbobot_c total_nilai_akhir "
                 "nilai_maksimum persentase_exact persentase_tampil kategori nama_file ukuran_byte sha256 jumlah_halaman "
                 "template_sha256 versi_mapping peringatan",
    "pdfbertandatangan": "export_id revisi menggantikan_id nama_file_asli ukuran_byte sha256 jumlah_halaman jumlah_halaman_sesuai "
                         "peringatan diupload_pada",
}


class BatasEkspor(ValueError):
    pass


@contextmanager
def pandangan_baca():
    # No Blob reads or user-facing streaming within these transactions.
    induk = connection.in_atomic_block
    with transaction.atomic():
        if connection.vendor == "postgresql" and not induk:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        yield


def _lokasi_query(qs, plkb):
    p = "" if plkb else "faskes__"
    return qs.annotate(m_wid=F(p + "wilayah_id"), m_kid=F(p + "kantor_id"),
                       m_kwid=F(p + "kantor__wilayah_id"), m_kanwil=F(p + "wilayah__nama"),
                       m_cabang=F(p + "kantor__nama"))


def _lokasi(b):
    cabang_sah = b["m_kid"] is not None and b["m_kwid"] == b["m_wid"]
    return {"wilayah_id": b["m_wid"], "kanwil": b["m_kanwil"], "kantor_id": b["m_kid"] if cabang_sah else None,
            "cabang": b["m_cabang"] if cabang_sah else "Belum terpetakan"}


def _baris(qs, plkb):
    query = queries._baris_plkb if plkb else queries._baris_kredensial
    kunci = (*queries.KOLOM, "m_wid", "m_kid", "m_kwid", "m_kanwil", "m_cabang", "dihapus_pada")
    return _lokasi_query(query(qs), plkb).annotate(dihapus_pada=F("penghapusan_monitoring__dihapus_pada")).values(*kunci)


def _pengajuan(b, terakhir):
    id_ = b["m_id"]
    if b["m_sumber"] == "PLKB":
        from uuid import UUID

        id_ = str(UUID(id_))
    return {
        "sumber": b["m_sumber"], "id": id_, "nama": b["m_nama"], "kode": b["m_kode"], "kategori": b["m_kategori"],
        "formulir": b["m_formulir"], "periode": b["m_periode"], "nomor": b["m_nomor"], "status": b["m_status"],
        "status_label": queries.LABEL_STATUS[b["m_status"]], "dibuat": b["m_dibuat"].isoformat(),
        "disimpan": max(b["m_diubah"], terakhir or b["m_diubah"]).isoformat(),
        "kanwil_snapshot": b["m_wilayah"], "cabang_tercatat": b["m_kantor"],
        "dihapus_pada": b["dihapus_pada"].isoformat() if b["dihapus_pada"] else None, **_lokasi(b),
    }


def _sidik(file):
    # Fingerprint of a storage key to revalidate version without adding the key to the archive or JSON response.
    return hashlib.sha256(str(file).encode()).hexdigest()


def _inventaris_file(ids, *, format_tersimpan=False):
    by_parent = defaultdict(list)
    count = 0
    for jenis, (model, parent, nama) in BERKAS.items():
        kolom = ["pk", parent, nama, "file", "sha256", "ukuran_byte"]
        if model is Dokumen:
            kolom += ["tipe_file", "jenis", "is_current"]
        qs = model.objects.filter(**{f"{parent}__in": ids}).order_by(parent, "pk").values(*kolom)
        for b in qs[:MAX_FILE_JOB + 1 - count].iterator(chunk_size=256):
            count += 1
            if count > MAX_FILE_JOB:
                raise BatasEkspor("Terlalu banyak dokumen; persempit filter dan ulangi.")
            ext = EKSTENSI_TIPE_FILE.get(b["tipe_file"], "bin") if model is Dokumen else "pdf"
            if format_tersimpan and model is Dokumen:
                ext = ekstensi_tersimpan(b["file"] or "", ext)
            size = b["ukuran_byte"]
            by_parent[str(b[parent])].append({
                "jenis": jenis, "id": b["pk"], "nama": b[nama], "ext": ext, "byte": size, "sha256": b["sha256"],
                "sidik": _sidik(b["file"]), "tipe": b.get("jenis", jenis), "current": b.get("is_current"),
                "galat": ("FILE_KOSONG" if not b["file"] or not size else "BATAS_FILE" if size > MAX_FILE else None),
            })
    return by_parent


def sejak_operasional(qs):
    return qs.filter(created_at__gte=BATAS_OPERASIONAL)


def inventaris(f, *, dihapus, lampiran, objek, tanpa_draft, tanpa_selesai, tanpa_ulang, sertakan_pra_operasional=False,
              format_tersimpan=False):
    """Freeze membership, file references and metadata in a short DB snapshot, never reading Blob.

    Returns (now, members, files, pra_operasional) where pra_operasional counts the rows matching every other filter
    that were created before BATAS_OPERASIONAL (excluded unless `sertakan_pra_operasional`)."""
    with pandangan_baca():
        now = timezone.now()
        rows = []
        pra_operasional = 0
        for d in (False, True) if dihapus else (False,):
            k, p = queries.terapkan_filter(*queries._dasar(dihapus=d), f)
            if tanpa_draft and not d:
                k = k.exclude(status="DRAFT")
                p = p.exclude(selesai=False, revisi=0)
            if tanpa_selesai:
                k = k.exclude(status="COMPLETED")
            if tanpa_ulang:
                k, p = k.filter(versi=1), p.filter(nomor_pengajuan=1)
            if f.kantor:  # match the Kanwil drill-down's handling of inconsistent rows
                k = k.filter(faskes__wilayah_id=F("faskes__kantor__wilayah_id"))
                p = p.filter(wilayah_id=F("kantor__wilayah_id"))
            if objek:
                k, p = (k.filter(pk=objek[1]), p.none()) if objek[0] == "KREDENSIAL" else (k.none(), p.filter(pk=objek[1]))
            pra_operasional += (k.filter(created_at__lt=BATAS_OPERASIONAL).count()
                                + p.filter(created_at__lt=BATAS_OPERASIONAL).count())
            if not sertakan_pra_operasional:
                k, p = sejak_operasional(k), sejak_operasional(p)
            for qs, plkb in ((k, False), (p, True)):
                rows.extend(_baris(qs, plkb).order_by("pk")[:MAX_ANGGOTA + 1 - len(rows)].iterator(chunk_size=256))
                if len(rows) > MAX_ANGGOTA:
                    raise BatasEkspor("Terlalu banyak pengajuan; persempit filter dan ulangi.")
        ids = [int(b["m_id"]) for b in rows if b["m_sumber"] == "KREDENSIAL"]
        # Small IN-lists also work on installations using older SQLite parameter limits.
        terakhir = {}
        for i in range(0, len(ids), 400):
            terakhir.update(queries._terakhir_disimpan(ids[i:i + 400]))
        files = _inventaris_file(ids, format_tersimpan=format_tersimpan) if lampiran else {}
    members = [_pengajuan(b, terakhir.get(int(b["m_id"])) if b["m_sumber"] == "KREDENSIAL" else None) for b in rows]
    members.sort(key=lambda m: (m["wilayah_id"], m["kantor_id"] or 0, m["sumber"], m["id"]))
    return now, members, files, pra_operasional


def ringkasan_kanwil():
    """One row per real Kanwil (master data, demo region excluded) for the per-Kanwil ZIP page.

    Counts only what a Kanwil ZIP contains: submissions created since BATAS_OPERASIONAL, deleted drafts excluded.
    Read in one short snapshot without reading answers, opening files, or creating a job."""
    with pandangan_baca():
        rows = {w["id"]: {**w, "jumlah": 0, "kantor_berisi": set(), "belum_terpetakan": 0, "lampiran": 0, "byte": 0,
                          "kantor": 0, "dihapus": 0}
                for w in Wilayah.objects.pilihan().order_by("nama").values("id", "nama")}
        for wid, n in (KantorCabang.objects.filter(wilayah_id__in=rows).order_by().values_list("wilayah_id")
                       .annotate(n=Count("pk"))):
            rows[wid]["kantor"] = n
        k, p = map(sejak_operasional, queries._dasar())
        for qs, plkb in ((k, False), (p, True)):
            grouped = (_lokasi_query(qs, plkb).order_by().values("m_wid", "m_kid", "m_kwid")
                       .annotate(jumlah=Count("pk")))
            for row in grouped:
                if row["m_wid"] not in rows:
                    continue
                r = rows[row["m_wid"]]
                r["jumlah"] += row["jumlah"]
                if row["m_kid"] is None or row["m_kwid"] != row["m_wid"]:
                    r["belum_terpetakan"] += row["jumlah"]
                else:
                    r["kantor_berisi"].add(row["m_kid"])
        for model, parent, _ in BERKAS.values():
            wilayah = parent.removesuffix("_id") + "__faskes__wilayah_id"
            for row in (model.objects.filter(**{f"{parent}__in": k.order_by().values("pk")}).order_by()
                        .values(wid=F(wilayah)).annotate(n=Count("pk"), b=Sum("ukuran_byte", default=0))):
                if row["wid"] in rows:
                    rows[row["wid"]]["lampiran"] += row["n"]
                    rows[row["wid"]]["byte"] += row["b"]
        for (qs, plkb) in zip(map(sejak_operasional, queries._dasar(dihapus=True)), (False, True)):
            field = "wilayah_id" if plkb else "faskes__wilayah_id"
            for wid, n in qs.order_by().values_list(field).annotate(n=Count("pk")):
                if wid in rows:
                    rows[wid]["dihapus"] += n
    return [{**r, "kantor_berisi": len(r["kantor_berisi"])} for r in rows.values()]


def kantor_kanwil(wilayah_id):
    """All branch offices of one Kanwil from master data, so that every KC has a folder in the Kanwil ZIP."""
    return list(KantorCabang.objects.filter(wilayah_id=wilayah_id).order_by("nama", "pk").values("id", "nama"))


def susun_bagian(job, members, files, *, semua=False):
    result = []
    part = None
    payload = 0

    def baru(wid):
        nonlocal part, payload
        if len(result) >= MAX_BAGIAN:
            raise BatasEkspor("Terlalu banyak bagian; persempit filter dan ulangi.")
        part = BagianEksporMonitoring(ekspor=job, wilayah_id=wid, nomor=len(result) + 1, jumlah=0, jumlah_file=0,
                                     byte_file=0, rencana={"anggota": [], "lampiran": []})
        result.append(part)
        payload = 0

    for member in members:
        wid = 0 if semua else member["wilayah_id"]
        if (part is None or part.wilayah_id != wid or part.jumlah == MAX_ANGGOTA_BAGIAN
                or payload + RESERVASI_JAWABAN > MAX_PAYLOAD):
            baru(wid)
        part.rencana["anggota"].append(member)
        member["bagian_jawaban"] = part.nomor
        part.jumlah += 1
        payload += RESERVASI_JAWABAN
        primary = part.nomor
        for f in files.get(member["id"], ()) if member["sumber"] == "KREDENSIAL" else ():
            size = 0 if f["galat"] else f["byte"]
            if part.jumlah_file == MAX_FILE_BAGIAN or payload + size > MAX_PAYLOAD:
                baru(wid)
            part.rencana["lampiran"].append({**f, "anggota": member, "bagian_jawaban": primary})
            part.jumlah_file += 1
            part.byte_file += size
            payload += size
    if semua and not result:
        baru(0)
    return result


def filter_job(f, *, objek, **opsi):
    data = asdict(f)
    data.pop("q")
    return {**data, **opsi, "objek": list(objek) if objek else None, "batas_operasional": BATAS_OPERASIONAL.isoformat()}


def _batas_tanggal(qs, f):
    # Simple exports always enforce the cutoff, including when reading frozen part references.
    if f.get("salinan_pdf") or not f.get("sertakan_pra_operasional", True):
        return sejak_operasional(qs)
    return qs


def pengajuan_tersedia(job, m):
    f = job.filter
    is_plkb = m["sumber"] == "PLKB"
    # Freeze filter membership, but never allow scope drift into another branch or a newly deleted draft.
    qs = _batas_tanggal(queries._dasar(dihapus=bool(m["dihapus_pada"]) and f["dihapus"])[int(is_plkb)], f)
    qs = _lokasi_query(qs, is_plkb).filter(pk=m["id"], m_wid=m["wilayah_id"])
    if m["kantor_id"] is not None:
        qs = qs.filter(m_kid=m["kantor_id"], m_kwid=m["wilayah_id"])
    else:
        qs = qs.filter(Q(m_kwid__isnull=True) | ~Q(m_kwid=m["wilayah_id"]))
    return qs


def anggota_bagian_tersedia(job, members):
    """Recheck metadata visibility in bulk, including items referenced only by continuation files."""
    available = set()
    grouped = defaultdict(list)
    for m in members:
        grouped[(m["sumber"], bool(m["dihapus_pada"]))].append(m)
    for (sumber, removed), rows in grouped.items():
        is_plkb = sumber == "PLKB"
        qs = _lokasi_query(_batas_tanggal(queries._dasar(dihapus=removed and job.filter["dihapus"])[int(is_plkb)], job.filter),
                           is_plkb)
        live = {str(pk): (wid, kid if kwid == wid else None) for pk, wid, kid, kwid in
                qs.filter(pk__in={r["id"] for r in rows}).values_list("pk", "m_wid", "m_kid", "m_kwid")}
        available.update((sumber, m["id"]) for m in rows if live.get(m["id"]) == (m["wilayah_id"], m["kantor_id"]))
    return available


def lampiran_tersedia(m, f):
    model, parent, _ = BERKAS[f["jenis"]]
    obj = model.objects.filter(pk=f["id"], **{parent: m["id"]}).only("file", "sha256", "ukuran_byte").first()
    return obj if obj and obj.ukuran_byte == f["byte"] and obj.sha256 == f["sha256"] and _sidik(obj.file) == f["sidik"] else None


def _field(obj):
    """Explicit allowlist: novel credential fields are never silently added to an export."""
    if obj is None:
        return None
    return {key: getattr(obj, key) for key in ("id", "created_at", "updated_at", *FIELD_ISIAN[obj._meta.model_name].split())}


def _banyak(qs):
    rows = []
    fields = ("id", "created_at", "updated_at", *FIELD_ISIAN[qs.model._meta.model_name].split())
    for obj in qs.order_by("pk").values(*fields)[:1001].iterator(chunk_size=50):
        if len(rows) == 1000:
            raise BatasEkspor("Batas baris data satu formulir terlampaui.")
        rows.append(obj)
    return rows


def _serialisasi_jawaban(out):
    data = json.dumps(out, cls=DjangoJSONEncoder, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) > MAX_JAWABAN:
        raise BatasEkspor("Batas byte satu formulir terlampaui.")
    return data


def objek_ekspor(job, m):
    """(object, current status) of one inventory member for the read-only Export PDF render, or None when it left the
    frozen scope. Call inside pandangan_baca(); the object is a Kredensial (RS/Pratama) or KredensialPLKB."""
    qs = pengajuan_tersedia(job, m)
    is_plkb = m["sumber"] == "PLKB"
    obj = (qs if is_plkb else qs.select_related(*BAGIAN_FORM)).first()
    if obj is None:
        return None
    return obj, _baris(qs, is_plkb).get()["m_status"]


def jawaban(job, m, *, dengan_panjang=False):
    with pandangan_baca():
        qs = pengajuan_tersedia(job, m)
        is_plkb = m["sumber"] == "PLKB"
        obj = (qs if is_plkb else qs.select_related(*BAGIAN_FORM)).first()
        if obj is None:
            return None
        rekam = _pengajuan(_baris(qs, is_plkb).get(), None if is_plkb else max(
            (getattr(obj, b).updated_at for b in BAGIAN_FORM if hasattr(obj, b)), default=obj.updated_at))
        out = {"pengajuan": rekam, "dibaca_pada": timezone.now().isoformat(),
               "berubah_sejak_inventaris": any(m[key] != value for key, value in rekam.items())}
        riwayat = {"status": "TIDAK_TERSEDIA", "versi": []}
        if is_plkb:
            out.update(plkb={"identitas": obj.identitas, "jawaban": obj.jawaban, "versi_katalog": obj.versi_katalog,
                             "selesai": obj.selesai, "revisi": obj.revisi},
                       scoring={"status": "TIDAK_DISIMPAN", "keterangan": "Nilai PLKB tidak dihitung ulang saat ekspor."})
        else:
            out.update({key: _field(getattr(obj, key, None)) for key in BAGIAN_FORM})
            out.update(kandidat_dokter=_banyak(obj.kandidat_dokter), rekap_sip=_banyak(obj.rekap_sip))
            out.update(verifikasi_daftar_dokter=_banyak(obj.verifikasi_daftar_dokter),
                       dokter_terverifikasi=_banyak(DokterTerverifikasi.objects.filter(verifikasi__kredensial=obj)),
                       dokumen=_banyak(obj.dokumen),
                       verifikasi_dokumen=_banyak(VerifikasiDokumen.objects.filter(dokumen__kredensial=obj)),
                       pdf_bertanda_tangan=_banyak(PDFBertandaTangan.objects.filter(export__kredensial=obj)))
            nilai = _banyak(obj.export_pdf.defer("snapshot"))
            # Versions of the final score are persisted separately from any current form answers.
            out["scoring"] = {"status": "HISTORI_PDF" if nilai else "TANPA_NILAI_AKHIR_TERSIMPAN", "versi_pdf": nilai,
                              "keterangan": "Nilai per aspek yang tersimpan ada pada bagian masing-masing. Nilai PDF adalah histori, bukan penilaian ulang."}
            out["berubah_sejak_inventaris"] |= any(
                row.get("updated_at", row.get("created_at", job.waktu)) > job.waktu
                for section in (out["dokumen"], out["verifikasi_dokumen"], out["rekap_sip"], out["kandidat_dokter"],
                                out["verifikasi_daftar_dokter"], out["dokter_terverifikasi"], nilai, out["pdf_bertanda_tangan"])
                for row in section)
        data = _serialisasi_jawaban(out)
        if not is_plkb and nilai:
            riwayat = ekspor_snapshot.riwayat(obj.export_pdf, nilai, out)
    payload = data[:-1] + b',"riwayat_snapshot_pdf":' + json.dumps(
        riwayat, cls=DjangoJSONEncoder, ensure_ascii=False, separators=(",", ":")).encode() + b"}"
    return (payload, len(data) - 1) if dengan_panjang else payload
