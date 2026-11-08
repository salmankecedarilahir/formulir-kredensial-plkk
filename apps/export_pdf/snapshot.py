"""Snapshot data final untuk export PDF resmi (Tahap 8).

    susun_snapshot(kredensial, review, tanggal_acuan)   Review FINAL -> dict JSON (disimpan apa adanya
                                                        pada ExportPDF.snapshot; tidak pernah diubah)
    isian(snapshot)                                     snapshot -> {kunci mapping: nilai} untuk overlay

Sumber data = objek Review Tahap 7 (`apps.kredensial.review.susun_review`): data tersimpan yang dinilai
Review (`BagianReview.data`), hasil aturan nilai per bagian (`BagianReview.evaluasi`, Tahap 4-6), dan
hasil nilai keseluruhan (`Review.hasil`, apps.scoring.kredensial). Modul ini TIDAK menghitung ulang
rumus apa pun: a, b, c, nilai berbobot, total, persentase, dan kategori disalin dari hasil Tahap 7;
nilai per butir disalin dari hasil Tahap 4-6. Yang ada di sini hanya pemeriksaan konsistensi (jumlah
nilai butir harus sama dengan nilai aspek) agar snapshot yang janggal tidak pernah menjadi dokumen.

Hanya data VERIFIED/final yang masuk: jawaban Legalitas yang lolos aturan Tahap 3 (bukan teks OCR),
jumlah dokter (daftar dokter FINAL pada credential lama; input jumlah + Rekap SIP Dokter pada credential baru),
dan jawaban yang sudah dicatat lewat "Simpan & Lanjutkan".
"""

from decimal import Decimal

from apps.aspek_lainnya import katalog as katalog_lainnya
from apps.kredensial.models import ITEM_LEGALITAS, JawabanLegalitas, JenisRumahSakit, StatusKepemilikan
from apps.sarpras import katalog as katalog_sarpras
from apps.sdm import katalog as katalog_sdm

VERSI_SNAPSHOT = 1

# Pilihan "Jumlah dokter umum" pada formulir menurut nilai butir hasil aturan Tahap 4
# (1-5 -> nilai 1, 6 atau lebih -> nilai 2 (kotak ">6" pada formulir); 0 tidak pernah final sehingga tidak pernah sampai ke sini).
PILIHAN_DOKTER_UMUM = {1: "1_5", 2: "LEBIH_6"}
PILIHAN_SPESIALIS = {0: "TIDAK", 1: "ADA"}


class SnapshotTidakValid(Exception):
    """Data Review tidak dapat dijadikan dokumen akhir (seharusnya sudah dicegah prasyarat Review)."""


def format_persentase(persentase_tampil):
    """Decimal 2 desimal (hasil apps.scoring.kredensial.bulatkan_persentase) -> "79,94%" (locale Indonesia)."""
    if not isinstance(persentase_tampil, Decimal):
        raise TypeError("persentase_tampil harus Decimal hasil bulatkan_persentase.")
    return f"{persentase_tampil:.2f}".replace(".", ",") + "%"


def _cek(kondisi, pesan):
    if not kondisi:
        raise SnapshotTidakValid(pesan)


def _dokumen_legalitas(evaluasi, tanggal_acuan):
    """Metadata dokumen Izin/SIP current (data TERVERIFIKASI saja; teks OCR tidak disalin)."""
    hasil = {}
    for butir, ev in (evaluasi or {}).items():
        daftar = []
        for dokumen in ev.dokumen:
            verifikasi = dokumen.verifikasi_terakhir
            daftar.append(
                {
                    "id": dokumen.pk,
                    "nama_file": dokumen.nama_file_asli,
                    "sha256": dokumen.sha256,
                    "status": str(dokumen.status_dokumen(tanggal_acuan)),
                    "nomor": verifikasi.nomor if verifikasi else None,
                    "tanggal_berakhir": verifikasi.tanggal_berakhir.isoformat()
                    if verifikasi and verifikasi.tanggal_berakhir
                    else None,
                }
            )
        hasil[butir] = {"dasar_ya": ev.dasar_ya, "keterangan": ev.pesan, "dokumen": daftar}
    return hasil


def _butir_per_kode(hasil_aspek):
    return {b.kode: b for b in hasil_aspek.butir}


def susun_snapshot(kredensial, review, *, tanggal_acuan):
    """Snapshot JSON dari Review yang FINAL. Lempar SnapshotTidakValid bila Review belum final/janggal."""
    nilai = review.hasil
    _cek(nilai.is_final, "Review belum FINAL.")
    bagian = review.per_kode

    # --- Identitas -------------------------------------------------------------------------------
    plkk = dict(bagian["identitas"].data["plkk"])
    pemilik = dict(bagian["identitas"].data["pemilik"])
    _cek(plkk.get("jenis") in JenisRumahSakit.values, "Jenis rumah sakit tidak valid.")
    _cek(plkk.get("status_kepemilikan") in StatusKepemilikan.values, "Status kepemilikan tidak valid.")

    # --- Legalitas -------------------------------------------------------------------------------
    jawaban_legalitas = dict(bagian["legalitas"].data["jawaban"])
    _cek(
        set(jawaban_legalitas) == set(ITEM_LEGALITAS)
        and all(v in (JawabanLegalitas.YA, JawabanLegalitas.TIDAK) for v in jawaban_legalitas.values()),
        "Jawaban Legalitas belum lengkap.",
    )

    # --- SDM (a) -----------------------------------------------------------------------------------
    sdm = bagian["sdm"]
    butir_sdm = _butir_per_kode(sdm.evaluasi)
    ringkasan = sdm.data["ringkasan"]
    _cek(ringkasan is not None, "Jumlah dokter belum tersedia.")
    _cek(
        all(ringkasan[k] is not None for k in ("dokter_umum", "dokter_spesialis", "total"))
        and all(v is not None for v in ringkasan["per_spesialisasi"].values()),
        "Jumlah dokter belum lengkap.",
    )
    umum = butir_sdm["jumlah_dokter_umum"]
    _cek(umum.final and umum.nilai in PILIHAN_DOKTER_UMUM, "Nilai jumlah dokter umum belum final.")
    spesialis = {}
    for kode, _label in katalog_sdm.SPESIALISASI_RESMI:
        b = butir_sdm[f"spesialis_{kode}"]
        _cek(b.final and b.nilai in PILIHAN_SPESIALIS, f"Nilai spesialis {kode} belum final.")
        spesialis[kode] = {"jumlah": ringkasan["per_spesialisasi"][kode], "nilai": b.nilai, "pilihan": PILIHAN_SPESIALIS[b.nilai]}
    manual = {}
    for nama in katalog_sdm.ITEM_MANUAL:
        b = butir_sdm[nama]
        jawaban = sdm.data["jawaban"][nama]
        _cek(b.final and jawaban in ("YA", "TIDAK"), f"Pilihan SDM {nama} belum final.")
        manual[nama] = {"pilihan": jawaban, "nilai": b.nilai}
    _cek(sum(b.nilai for b in butir_sdm.values()) == nilai.a == sdm.evaluasi.nilai_aspek, "Nilai Aspek (a) tidak konsisten.")

    # --- Sarpras (b) / Aspek Lainnya (c) -----------------------------------------------------------
    def _aspek_katalog(kode_bagian, katalog, nilai_aspek, label):
        b = bagian[kode_bagian]
        per_kode = _butir_per_kode(b.evaluasi)
        hasil = {}
        for butir in katalog.SEMUA_BUTIR:
            nb = per_kode[butir.kode]
            pilihan = b.data["jawaban"][butir.kode]
            _cek(nb.final and butir.ambil_pilihan(pilihan) is not None, f"{label} {butir.kode} belum final.")
            hasil[butir.kode] = {"pilihan": pilihan, "nilai": nb.nilai}
        _cek(sum(v["nilai"] for v in hasil.values()) == nilai_aspek == b.evaluasi.nilai_aspek, f"Nilai {label} tidak konsisten.")
        return hasil

    sarpras = _aspek_katalog("sarana", katalog_sarpras, nilai.b, "Sarana dan Prasarana")
    lainnya = _aspek_katalog("lainnya", katalog_lainnya, nilai.c, "Aspek Lainnya")

    return {
        "versi_snapshot": VERSI_SNAPSHOT,
        "tanggal_acuan": tanggal_acuan.isoformat(),
        "kredensial": {
            "id": kredensial.pk,
            "nama_faskes": kredensial.nama_faskes_snapshot,
            "kode_faskes": kredensial.kode_faskes_snapshot,
            "wilayah": kredensial.wilayah_snapshot,
            "periode": kredensial.periode,
            "versi": kredensial.versi,
        },
        "identitas_plkk": {"nama": kredensial.nama_faskes_snapshot, **plkk},
        "identitas_pemilik": pemilik,
        "pengesahan": dict(bagian["identitas"].data["pengesahan"]),
        "legalitas": {"jawaban": jawaban_legalitas, "dokumen": _dokumen_legalitas(bagian["legalitas"].evaluasi, tanggal_acuan)},
        "sdm": {
            "daftar_final_id": sdm.data["daftar_final_id"],
            # Credential baru: "JUMLAH" + Rekap SIP Dokter (metadata dokumen); credential lama: "DAFTAR_DOKTER".
            "mode_input": sdm.data["mode_input"],
            "rekap_sip": sdm.data["rekap_sip"],
            "jumlah_dokter": {
                "dokter_umum": ringkasan["dokter_umum"],
                "dokter_spesialis": ringkasan["dokter_spesialis"],
                "dokter_lainnya": ringkasan["dokter_lainnya"],
                "total": ringkasan["total"],
            },
            "dokter_umum": {"jumlah": ringkasan["dokter_umum"], "nilai": umum.nilai, "pilihan": PILIHAN_DOKTER_UMUM[umum.nilai]},
            "spesialis": spesialis,
            "manual": manual,
            "nilai_aspek": nilai.a,
        },
        "sarpras": {"butir": sarpras, "nilai_aspek": nilai.b},
        "aspek_lainnya": {"butir": lainnya, "nilai_aspek": nilai.c},
        "nilai": {
            "a": nilai.a,
            "b": nilai.b,
            "c": nilai.c,
            "bobot": {k.kode: k.bobot for k in nilai.komponen},
            "nilai_berbobot_a": nilai.weighted_a,
            "nilai_berbobot_b": nilai.weighted_b,
            "nilai_berbobot_c": nilai.weighted_c,
            "total": nilai.total,
            "maksimum": nilai.maksimum,
            "persentase_exact": str(nilai.persentase_exact),  # Fraction "pembilang/penyebut" (eksak, tanpa float)
            "persentase_tampil": format_persentase(nilai.persentase_tampil),
            "kategori": nilai.kategori,
        },
    }


def isian(snapshot):
    """{kunci mapping: nilai} untuk overlay. Teks = str; Pilihan = {"pilihan", "nilai", "keterangan"}."""
    plkk = snapshot["identitas_plkk"]
    pemilik = snapshot["identitas_pemilik"]
    hasil = {
        "identitas.nama": plkk["nama"],
        "identitas.alamat": plkk["alamat"],
        "identitas.kode_pos": plkk["kode_pos"],
        "identitas.nomor_telepon": plkk["nomor_telepon"],
        "identitas.email": plkk["email"] or "-",  # e-mail opsional (Tahap 2): "-" = memang tidak ada
        "identitas.npwp": plkk["npwp"],
        "identitas.jenis": {"pilihan": plkk["jenis"]},
        "identitas.status_kepemilikan": {"pilihan": plkk["status_kepemilikan"]},
        "identitas.nama_dokter_penanggung_jawab": plkk["nama_dokter_penanggung_jawab"],
        "identitas.nomor_telepon_dokter_penanggung_jawab": plkk["nomor_telepon_dokter_penanggung_jawab"],
        "pemilik.nama_pemilik_pimpinan": pemilik["nama_pemilik_pimpinan"],
        "pemilik.nomor_telepon": pemilik["nomor_telepon"],
        "pemilik.email": pemilik["email"] or "-",
    }
    for nama, jawaban in snapshot["legalitas"]["jawaban"].items():
        hasil[f"legalitas.{nama}"] = {"pilihan": jawaban}

    sdm = snapshot["sdm"]
    umum = sdm["dokter_umum"]
    hasil["sdm.jumlah_dokter_umum"] = {
        "pilihan": umum["pilihan"],
        "nilai": umum["nilai"],
        "keterangan": f"(jumlah dokter umum: {umum['jumlah']})",
    }
    for kode, data in sdm["spesialis"].items():
        hasil[f"sdm.spesialis.{kode}"] = {"pilihan": data["pilihan"], "nilai": data["nilai"]}
    for nama, data in sdm["manual"].items():
        hasil[f"sdm.{nama}"] = {"pilihan": data["pilihan"], "nilai": data["nilai"]}
    for awalan, kunci in (("sarpras", "sarpras"), ("lainnya", "aspek_lainnya")):
        for kode, data in snapshot[kunci]["butir"].items():
            hasil[f"{awalan}.{kode}"] = {"pilihan": data["pilihan"], "nilai": data["nilai"]}

    nilai = snapshot["nilai"]
    hasil.update(
        {
            "nilai.a": str(nilai["a"]),
            "nilai.b": str(nilai["b"]),
            "nilai.c": str(nilai["c"]),
            "akhir.total_nilai.a": str(nilai["a"]),
            "akhir.total_nilai.b": str(nilai["b"]),
            "akhir.total_nilai.c": str(nilai["c"]),
            "akhir.nilai_akhir.a": str(nilai["nilai_berbobot_a"]),
            "akhir.nilai_akhir.b": str(nilai["nilai_berbobot_b"]),
            "akhir.nilai_akhir.c": str(nilai["nilai_berbobot_c"]),
            "akhir.total_nilai_akhir": str(nilai["total"]),
            "akhir.nilai_kredensial": nilai["persentase_tampil"],
            "akhir.kategori": {"pilihan": nilai["kategori"]},
        }
    )
    return hasil
