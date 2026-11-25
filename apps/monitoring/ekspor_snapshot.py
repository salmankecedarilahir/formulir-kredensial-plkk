"""Projection of the stored RS v1 and Pratama PDF snapshots. Never regenerate a PDF or score."""

import json
from datetime import date, datetime

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Case, F, JSONField, TextField, Value, When
from django.db.models.functions import Cast, Length

from apps.aspek_lainnya import katalog as lainnya
from apps.kredensial.models import ITEM_LEGALITAS, IdentitasPLKK
from apps.pratama import katalog as pratama
from apps.sarpras import katalog as sarpras
from apps.sdm import katalog as sdm

MAX_RIWAYAT = 1024 * 1024
SKALAR = object()
_LEWATI = object()


def kolom(nama):
    return dict.fromkeys(nama.split() if isinstance(nama, str) else nama, SKALAR)


_PILIHAN = kolom("pilihan nilai")
_IDENTITAS_PRATAMA = kolom(i["kode"] for i in (*pratama.IDENTITAS, *pratama.PENGESAHAN))
_JAWABAN_PRATAMA = kolom(i["kode"] for i in (*pratama.LEGALITAS, *pratama.ITEM_SKOR))
_NILAI = {**kolom("a b c nilai_berbobot_a nilai_berbobot_b nilai_berbobot_c total maksimum persentase_exact persentase_tampil kategori"),
          "bobot": kolom("a b c")}
_LAMPIRAN = {**kolom("halaman_formulir halaman_daftar_lampiran jumlah_halaman_total dokumen_diganti_tidak_dilampirkan"),
             "dokumen": [kolom("nomor dokumen_id jenis jenis_label nama_file_asli tipe_file sha256 jumlah_halaman halaman_awal halaman_akhir")]}
_LEGAL_DOC = {**kolom("dasar_ya keterangan"),
              "dokumen": [kolom("id nama_file sha256 status nomor tanggal_berakhir")]}
_SKEMA_RS = {
    **kolom("versi_snapshot tanggal_acuan"),
    "kredensial": kolom("id nama_faskes kode_faskes wilayah periode versi"),
    "identitas_plkk": kolom("nama alamat kode_pos nomor_telepon email npwp jenis status_kepemilikan "
                           "nama_dokter_penanggung_jawab nomor_telepon_dokter_penanggung_jawab"),
    "identitas_pemilik": kolom("nama_pemilik_pimpinan nomor_telepon email"),
    "pengesahan": kolom(IdentitasPLKK.FIELD_PENGESAHAN),
    "legalitas": {"jawaban": kolom(ITEM_LEGALITAS),
                  "dokumen": dict.fromkeys(("izin_operasional", "surat_izin_praktik", "npwp", "peserta_bpjs_ketenagakerjaan",
                                            "jenis_rumah_sakit_umum_atau_khusus"), _LEGAL_DOC)},
    "sdm": {**kolom("daftar_final_id mode_input nilai_aspek"),
            "rekap_sip": kolom("id nama_file sha256"),
            "jumlah_dokter": kolom("dokter_umum dokter_spesialis dokter_lainnya total"),
            "dokter_umum": kolom("jumlah nilai pilihan"),
            "spesialis": dict.fromkeys((kode for kode, _ in sdm.SPESIALISASI_RESMI), kolom("jumlah nilai pilihan")),
            "manual": dict.fromkeys(sdm.ITEM_MANUAL, _PILIHAN)},
    "sarpras": {"nilai_aspek": SKALAR, "butir": dict.fromkeys((i.kode for i in sarpras.SEMUA_BUTIR), _PILIHAN)},
    "aspek_lainnya": {"nilai_aspek": SKALAR, "butir": dict.fromkeys((i.kode for i in lainnya.SEMUA_BUTIR), _PILIHAN)},
    "nilai": _NILAI, "lampiran": _LAMPIRAN,
}
_SKEMA_PRATAMA = {
    **kolom("jenis_formulir katalog_versi revisi_formulir"),
    "faskes": kolom("kode nama wilayah periode"), "identitas": _IDENTITAS_PRATAMA, "jawaban": _JAWABAN_PRATAMA,
    "nilai": _NILAI, "lampiran": _LAMPIRAN,
}


def _proyeksi(nilai, skema):
    """Count excluded keys/invalid subtrees without returning those names or values."""
    if nilai is None:
        return None, 0
    if skema is SKALAR:
        return (nilai, 0) if isinstance(nilai, (str, int, float, bool)) else (_LEWATI, 1)
    if isinstance(skema, dict) and isinstance(nilai, dict):
        hasil, diabaikan = {}, 0
        for key, raw in nilai.items():
            data, n = _proyeksi(raw, skema[key]) if key in skema else (_LEWATI, 1)
            diabaikan += n
            if data is not _LEWATI:
                hasil[key] = data
        return hasil, diabaikan
    if isinstance(skema, list) and isinstance(nilai, list):
        hasil, diabaikan = [], 0
        for raw in nilai:
            data, n = _proyeksi(raw, skema[0])
            diabaikan += n
            if data is not _LEWATI:
                hasil.append(data)
        return hasil, diabaikan
    return _LEWATI, 1


def _peta(nilai):
    return nilai if isinstance(nilai, dict) else {}


def _bandingkan(data, sekarang, schema):
    dibandingkan = berbeda = 0

    def pasangan(dulu, kini):
        nonlocal dibandingkan, berbeda
        for k, value in _peta(dulu).items():
            if k not in kini:
                continue
            current = kini[k]
            if isinstance(current, (date, datetime)):
                current = current.isoformat()
            dibandingkan += 1
            berbeda += type(value) is not type(current) or value != current

    if schema == "PRATAMA":
        form = _peta(sekarang.get("pratama"))
        for k in ("identitas", "jawaban"):
            pasangan(data.get(k), _peta(form.get(k)))
    else:
        identitas = _peta(sekarang.get("identitas_plkk"))
        pasangan(data.get("identitas_plkk"), {**identitas, "nama": sekarang["pengajuan"]["nama"]})
        pasangan(data.get("identitas_pemilik"), _peta(sekarang.get("identitas_pemilik")))
        pasangan(data.get("pengesahan"), {k: identitas[k] or "" for k in IdentitasPLKK.FIELD_PENGESAHAN if k in identitas})
        pasangan(_peta(data.get("legalitas")).get("jawaban"), _peta(sekarang.get("aspek_legalitas")))
        sdm_lama = _peta(data.get("sdm"))
        sdm_kini = _peta(sekarang.get("aspek_sdm"))
        if sdm_lama.get("mode_input") == "JUMLAH":
            pasangan({"jumlah_dokter_umum": _peta(sdm_lama.get("dokter_umum")).get("jumlah")}
                     if "jumlah" in _peta(sdm_lama.get("dokter_umum")) else {}, sdm_kini)
            pasangan({f"jumlah_{kode}": item["jumlah"] for kode, item in _peta(sdm_lama.get("spesialis")).items()
                      if "jumlah" in _peta(item)}, sdm_kini)
        else:
            pasangan({k: sdm_lama[k] for k in ("daftar_final_id",) if k in sdm_lama}, sdm_kini)
        for atas, bawah, kini in ((sdm_lama, "manual", sdm_kini),
                                  (_peta(data.get("sarpras")), "butir", _peta(sekarang.get("aspek_sarpras"))),
                                  (_peta(data.get("aspek_lainnya")), "butir", _peta(sekarang.get("aspek_lainnya")))):
            pasangan({k: v["pilihan"] for k, v in _peta(atas.get(bawah)).items() if "pilihan" in _peta(v)}, kini)
    return (bool(berbeda) if dibandingkan else None), dibandingkan


def _bytes(data):
    return json.dumps(data, cls=DjangoJSONEncoder, ensure_ascii=False, separators=(",", ":")).encode()


def _satu(mentah, sekarang):
    if mentah in (None, {}):
        return {"status": "TIDAK_TERSEDIA"}
    if not isinstance(mentah, dict):
        return {"status": "SKEMA_TIDAK_DIKENAL"}
    if mentah.get("jenis_formulir") == "PRATAMA":
        nama, skema = "PRATAMA", _SKEMA_PRATAMA
    elif type(mentah.get("versi_snapshot")) is int and mentah["versi_snapshot"] == 1:
        nama, skema = "RS_V1", _SKEMA_RS
        id_lama = _peta(mentah.get("kredensial")).get("id")
        if id_lama is not None and str(id_lama) != sekarang["pengajuan"]["id"]:
            return {"status": "REFERENSI_TIDAK_COCOK"}
    else:
        return {"status": "SKEMA_TIDAK_DIKENAL"}
    bersih, dikecualikan = _proyeksi(mentah, skema)
    beda, jumlah = _bandingkan(bersih, sekarang, nama)
    return {"status": "TERSEDIA_DENGAN_PENGECUALIAN" if dikecualikan else "TERSEDIA", "skema": nama,
            "snapshot": bersih, "field_dikecualikan": dikecualikan,
            "berbeda_dari_jawaban_sekarang": beda, "jumlah_field_dibandingkan": jumlah}


def riwayat(qs, metadata, sekarang):
    """Read each stored version in small batches. Keep a manifest entry even if its payload exceeds the budget."""
    hasil = {"status": "TIDAK_TERSEDIA", "versi": []}
    if not metadata:
        return hasil
    # Reserve room for every version's metadata; only add capped snapshot payloads afterwards.
    versi = [{"pdf_id": r["id"], "versi_pdf": r["versi"], "dibuat_pada": r["dibuat_pada"],
              "sha256_pdf": r["sha256"], "status": "BATAS_RIWAYAT"} for r in metadata]
    hasil["versi"] = versi
    ruang = MAX_RIWAYAT - len(_bytes(hasil)) - 64
    query = qs.annotate(panjang=Length(Cast("snapshot", TextField()))).annotate(
        isi=Case(When(panjang__lte=MAX_RIWAYAT, then=F("snapshot")), default=Value(None), output_field=JSONField()))
    for indeks in range(0, len(versi), 8):
        batch = versi[indeks:indeks + 8]
        mentah = {pk: (panjang, isi) for pk, panjang, isi in
                  query.filter(pk__in=[v["pdf_id"] for v in batch]).values_list("pk", "panjang", "isi")}
        for record in batch:
            panjang, isi = mentah[record["pdf_id"]]
            if panjang > MAX_RIWAYAT:
                continue
            tambahan = _satu(isi, sekarang)
            delta = len(_bytes(tambahan))
            if delta <= ruang:
                record.update(tambahan)
                ruang -= delta
    if any(v["status"] != "TERSEDIA" for v in versi):
        hasil["status"] = "PARSIAL"
    elif any(v["status"] == "TERSEDIA" for v in versi):
        hasil["status"] = "TERSEDIA"
    return hasil
