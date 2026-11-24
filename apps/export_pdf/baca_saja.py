"""Render BACA-SAJA Export PDF untuk ekspor monitoring (Download Semua Formulir per Kanwil).

Memakai generator dan template ASLI setiap formulir, bukan tata letak baru:

    RS (termasuk Faskes Baru berformulir RS)   overlay.buat_pdf di atas template resmi 4 halaman + lampiran.gabungkan
    Pratama (termasuk Faskes Baru Pratama)     apps.pratama.pdf.formulir + lampiran.gabungkan (bila ada lampiran)
    PLKB                                       apps.plkb.pdf.formulir

Susunan hasil sama dengan Export PDF individual (formulir resmi, lalu Daftar Lampiran + dokumen asli current untuk
RS/Pratama). Bedanya hanya gerbang status: export resmi menolak formulir yang belum lengkap/belum FINAL, sedangkan
jalur ini merender SELURUH jawaban yang tersimpan untuk Draft, Sedang Diisi, Siap TTD, dan Selesai:

- jawaban yang belum diisi dibiarkan kosong pada template (tanpa tanda, kolom Nilai kosong);
- nilai butir/aspek hanya dicetak bila aturan nilai yang sama dengan export resmi sudah menetapkannya (nilai butir
  final, Nilai Aspek bagian yang SIAP); total, persentase, dan kategori hanya bila Review FINAL (RS) / isian lengkap
  (Pratama, PLKB). Tidak ada nilai yang dikarang;
- formulir RS yang Review-nya FINAL memakai snapshot.susun_snapshot + snapshot.isian yang sama persis dengan export resmi.

Tidak ada yang ditulis: tidak membuat ExportPDF, tidak mengubah status, nilai, jawaban, verifikasi, atau tanda tangan,
dan tidak menyimpan file. Tanda tangan tidak pernah digambar (kolom tanda tangan template tetap kosong). PDF resmi dan
PDF bertanda tangan yang sudah tersimpan tidak disentuh (ikut ZIP sebagai file aslinya).

Dua tahap agar baca database tetap di dalam transaksi baca-saja yang singkat dan pembacaan Blob di luarnya:
    bahan = formulir(obj)     database + CPU saja (panggil di dalam ekspor_data.pandangan_baca)
    hasil = selesaikan(bahan) gabung lampiran (membaca storage); batas MAX_PDF agar satu respons muat batas Vercel
"""

import hashlib
from dataclasses import dataclass, field
from types import SimpleNamespace

from apps.documents import masa_berlaku
from apps.faskes import klasifikasi
from apps.kredensial import review
from apps.kredensial.models import JawabanLegalitas
from apps.aspek_lainnya import katalog as katalog_lainnya
from apps.sarpras import katalog as katalog_sarpras
from apps.sdm import katalog as katalog_sdm

from . import lampiran, mapping, overlay, services, snapshot

MIB = 1024 * 1024
# Satu PDF = satu respons Vercel Function (batas 4,5 MB); sama dengan EXPORT_PDF_UKURAN_MAKS_MB Production (4).
MAX_PDF = 4 * MIB

LAMPIRAN_TERGABUNG = "TERGABUNG"  # Daftar Lampiran + dokumen asli current di dalam PDF, seperti export individual
LAMPIRAN_TIDAK_ADA = "TIDAK_ADA"  # Pratama/PLKB tanpa lampiran: export individual juga hanya formulir
LAMPIRAN_TERPISAH = "TERPISAH"  # gabungan ditolak (batas ukuran / file bermasalah): hanya formulir; file asli tetap di ZIP


class RenderGagal(Exception):
    """PDF tidak dapat dirender. `kode` aman untuk log/respons (tanpa isian pengguna)."""

    def __init__(self, kode):
        self.kode = kode
        super().__init__(kode)


@dataclass
class Bahan:
    data: bytes
    kredensial: object = None  # None = tanpa tahap lampiran (PLKB, Pratama tanpa lampiran)
    catatan: list = field(default_factory=list)


@dataclass
class Hasil:
    data: bytes
    lampiran: str
    catatan: list = field(default_factory=list)

    @property
    def sha256(self):
        return hashlib.sha256(self.data).hexdigest()


def formulir(obj):
    """Tahap database: formulir resmi terisi (bytes) untuk Kredensial (RS/Pratama) atau KredensialPLKB."""
    from apps.plkb.models import KredensialPLKB

    try:
        if isinstance(obj, KredensialPLKB):
            return _plkb(obj)
        if obj.jenis_formulir == klasifikasi.FORMULIR_PRATAMA:
            return _pratama(obj)
        return _rs(obj)
    except RenderGagal:
        raise
    except Exception as exc:  # noqa: BLE001 - pesan reportlab/pypdf dapat memuat isian pengguna: jangan diteruskan
        raise RenderGagal("RENDER_GAGAL") from exc


def selesaikan(bahan):
    """Tahap storage: gabung Daftar Lampiran + dokumen asli seperti export individual (lampiran.gabungkan)."""
    data, status, catatan = bahan.data, LAMPIRAN_TIDAK_ADA, list(bahan.catatan)
    if bahan.kredensial is not None:
        try:
            data = lampiran.gabungkan(bahan.kredensial, SimpleNamespace(data=bahan.data), versi=0, batas=MAX_PDF).data
            status = LAMPIRAN_TERGABUNG
        except lampiran.StorageSementaraGagal as exc:  # transient: the browser retries instead of a form-only PDF
            raise RenderGagal("STORAGE_GAGAL") from exc
        except lampiran.LampiranGagal:
            # Export individual akan ditolak pada kondisi ini; ZIP tetap memuat formulir resmi + seluruh file asli.
            status = LAMPIRAN_TERPISAH
            catatan.append("LAMPIRAN_TIDAK_DAPAT_DIGABUNG")
        except Exception as exc:  # noqa: BLE001 - never pass renderer text (user data) through
            raise RenderGagal("RENDER_GAGAL") from exc
    if len(data) > MAX_PDF:
        raise RenderGagal("BATAS_UKURAN_PDF")
    return Hasil(data=data, lampiran=status, catatan=catatan)


def render(obj):
    """formulir + selesaikan sekaligus (dipakai test dan pemanggil tanpa pemisahan transaksi)."""
    return selesaikan(formulir(obj))


# ---------------------------------------------------------------------------
# RS: overlay di atas template resmi
# ---------------------------------------------------------------------------


def _rs(kredensial):
    tanggal_acuan = masa_berlaku.hari_ini()
    hasil_review = review.susun_review(kredensial, tanggal_acuan=tanggal_acuan)  # tidak menulis ke database
    isian = None
    if hasil_review.hasil.is_final:
        try:
            data_snapshot = snapshot.susun_snapshot(kredensial, hasil_review, tanggal_acuan=tanggal_acuan)
            isian, pengesahan, sebagian = snapshot.isian(data_snapshot), data_snapshot.get("pengesahan"), False
        except snapshot.SnapshotTidakValid:
            isian = None
    if isian is None:
        isian, sebagian = isian_sebagian(kredensial, hasil_review), True
        pengesahan = hasil_review.per_kode["identitas"].data["pengesahan"]
    try:
        template_bytes, _sha = services.baca_template()
    except services.TemplateTidakValid as exc:
        raise RenderGagal("TEMPLATE_TIDAK_VALID") from exc
    hasil = overlay.buat_pdf(
        template_bytes, isian, pengesahan=pengesahan, sebagian=sebagian,
        footer=services.teks_footer(kredensial, None, None),
        metadata={"/Title": f"Formulir Kredensial PLKK Rumah Sakit - {kredensial.kode_faskes_snapshot} - "
                            f"{kredensial.periode}"},
    )
    return Bahan(data=hasil.data, kredensial=kredensial)  # export RS selalu menyertakan Daftar Lampiran


def _pilihan(kunci, kode):
    """{"pilihan": kode} bila kode adalah opsi template untuk `kunci`; selain itu None (dibiarkan kosong)."""
    return {"pilihan": kode} if isinstance(kode, str) and kode in mapping.MAPPING[kunci].opsi else None


def isian_sebagian(kredensial, hasil_review):
    """Isian overlay dari data tersimpan yang dinilai Review, untuk formulir yang BELUM FINAL.

    Aturan sama dengan snapshot.isian, hanya tanpa syarat lengkap: kunci yang datanya belum ada tidak diisi.
    Nilai berasal dari hasil aturan nilai Review (tidak dihitung di sini)."""
    bagian = hasil_review.per_kode
    out = {}

    def teks(kunci, nilai):
        if nilai not in (None, ""):
            out[kunci] = str(nilai)

    def pilih(kunci, kode, nilai=None, keterangan=None):
        isi = _pilihan(kunci, kode)
        if isi is not None:
            if nilai is not None:
                isi["nilai"] = nilai
            if keterangan:
                isi["keterangan"] = keterangan
            out[kunci] = isi

    # Identitas (e-mail kosong dicetak "-" hanya bila Identitas sudah lengkap, sama dengan export resmi).
    identitas = bagian["identitas"]
    plkk, pemilik = identitas.data["plkk"], identitas.data["pemilik"]
    teks("identitas.nama", kredensial.nama_faskes_snapshot)
    for nama in ("alamat", "kode_pos", "nomor_telepon", "npwp", "nama_dokter_penanggung_jawab",
                 "nomor_telepon_dokter_penanggung_jawab"):
        teks(f"identitas.{nama}", plkk.get(nama))
    teks("identitas.email", plkk.get("email") or ("-" if identitas.siap else None))
    pilih("identitas.jenis", plkk.get("jenis"))
    pilih("identitas.status_kepemilikan", plkk.get("status_kepemilikan"))
    teks("pemilik.nama_pemilik_pimpinan", pemilik.get("nama_pemilik_pimpinan"))
    teks("pemilik.nomor_telepon", pemilik.get("nomor_telepon"))
    teks("pemilik.email", pemilik.get("email") or ("-" if identitas.siap else None))

    # A. Legalitas: jawaban Ya/Tidak tersimpan.
    for nama, jawaban in (bagian["legalitas"].data.get("jawaban") or {}).items():
        if f"legalitas.{nama}" in mapping.MAPPING and jawaban in (JawabanLegalitas.YA, JawabanLegalitas.TIDAK):
            pilih(f"legalitas.{nama}", jawaban)

    # B. SDM: pilihan dokter umum/spesialis mengikuti nilai butir yang final (sama dengan snapshot), butir manual = jawaban.
    sdm = bagian["sdm"]
    butir = {b.kode: b for b in (sdm.evaluasi.butir if sdm.evaluasi else ())}
    ringkasan = sdm.data.get("ringkasan") or {}
    umum = butir.get("jumlah_dokter_umum")
    if umum is not None and umum.final and umum.nilai in snapshot.PILIHAN_DOKTER_UMUM:
        jumlah = ringkasan.get("dokter_umum")
        pilih("sdm.jumlah_dokter_umum", snapshot.PILIHAN_DOKTER_UMUM[umum.nilai], umum.nilai,
              f"(jumlah dokter umum: {jumlah})" if jumlah is not None else None)
    for kode, _label in katalog_sdm.SPESIALISASI_RESMI:
        b = butir.get(f"spesialis_{kode}")
        if b is not None and b.final and b.nilai in snapshot.PILIHAN_SPESIALIS:
            pilih(f"sdm.spesialis.{kode}", snapshot.PILIHAN_SPESIALIS[b.nilai], b.nilai)
    jawaban_sdm = sdm.data.get("jawaban") or {}
    for nama in katalog_sdm.ITEM_MANUAL:
        b = butir.get(nama)
        if jawaban_sdm.get(nama) in ("YA", "TIDAK"):
            pilih(f"sdm.{nama}", jawaban_sdm[nama], b.nilai if b is not None and b.final else None)

    # C. Sarana dan Prasarana, D. Aspek Lainnya.
    for awalan, kode_bagian, katalog in (("sarpras", "sarana", katalog_sarpras), ("lainnya", "lainnya", katalog_lainnya)):
        b_bagian = bagian[kode_bagian]
        per_kode = {b.kode: b for b in (b_bagian.evaluasi.butir if b_bagian.evaluasi else ())}
        jawaban = b_bagian.data.get("jawaban") or {}
        for item in katalog.SEMUA_BUTIR:
            kode = jawaban.get(item.kode)
            if kode and item.ambil_pilihan(kode) is not None:
                nb = per_kode.get(item.kode)
                pilih(f"{awalan}.{item.kode}", kode, nb.nilai if nb is not None and nb.final else None)

    # Nilai Aspek (a)/(b)/(c) hanya untuk bagian yang SIAP (Review); total/persentase/kategori hanya bila FINAL,
    # dan formulir FINAL selalu lewat snapshot resmi, jadi baris itu dibiarkan kosong di sini.
    for huruf, komponen in zip("abc", hasil_review.hasil.komponen):
        if komponen.nilai is not None:
            out[f"nilai.{huruf}"] = str(komponen.nilai)
            out[f"akhir.total_nilai.{huruf}"] = str(komponen.nilai)
            out[f"akhir.nilai_akhir.{huruf}"] = str(komponen.nilai_berbobot)
    return out


# ---------------------------------------------------------------------------
# Pratama dan PLKB: tata letak formulir resmi (FormLayout)
# ---------------------------------------------------------------------------


def _saring(jawaban, items):
    """Jawaban yang sesuai butir/pilihan template saat ini; jawaban lain tidak memiliki tempat pada template."""
    jawaban = jawaban if isinstance(jawaban, dict) else {}
    pilihan = {i["kode"]: {p["kode"] for p in i["pilihan"]} for i in items}
    sah = {k: v for k, v in jawaban.items() if k in pilihan and isinstance(v, str) and v in pilihan[k]}
    di_luar = sum(1 for k, v in jawaban.items() if k not in sah and v not in (None, ""))
    return sah, di_luar


def _catatan(versi_record, versi_katalog, di_luar):
    catatan = []
    if versi_record != versi_katalog:
        catatan.append("VERSI_KATALOG_BERBEDA")
    if di_luar:
        catatan.append(f"JAWABAN_DI_LUAR_TEMPLATE:{di_luar}")
    return catatan


def _pratama(kredensial):
    from apps.pratama import katalog
    from apps.pratama import pdf as pdf_pratama
    from apps.pratama.models import FormulirPratama
    from apps.pratama.scoring import hitung
    from apps.sdm.models import DokterRekapSIP

    record = FormulirPratama.objects.filter(kredensial=kredensial).first()
    identitas = record.identitas if record is not None and isinstance(record.identitas, dict) else {}
    jawaban, di_luar = _saring(record.jawaban if record is not None else {}, (*katalog.ITEM_SKOR, *katalog.LEGALITAS))
    data = pdf_pratama.formulir(kredensial, SimpleNamespace(identitas=identitas, jawaban=jawaban), hitung(jawaban))
    catatan = _catatan(record.versi_katalog if record is not None else katalog.VERSI, katalog.VERSI, di_luar)
    # Sama dengan pdf_pratama.bangun_export: Daftar Lampiran hanya bila ada dokumen atau baris Rekap SIP Dokter.
    ada_lampiran = (lampiran.dokumen_lampiran(kredensial)
                    or DokterRekapSIP.objects.filter(kredensial=kredensial).exists())
    return Bahan(data=data, kredensial=kredensial if ada_lampiran else None, catatan=catatan)


def _plkb(record):
    from apps.plkb import katalog
    from apps.plkb import pdf as pdf_plkb
    from apps.plkb.scoring import hitung

    identitas = record.identitas if isinstance(record.identitas, dict) else {}
    jawaban, di_luar = _saring(record.jawaban, (*katalog.LEGALITAS, *katalog.ITEM_SKOR))
    tampil = SimpleNamespace(nama=record.nama, identitas=identitas)
    # Baris identitas sama dengan apps.plkb.services.hasil (yang menolak versi katalog lama).
    data = pdf_plkb.formulir(tampil, jawaban, hitung(jawaban),
                             [(i["label"], identitas.get(i["kode"], "")) for i in katalog.IDENTITAS[:6]],
                             [(i["label"], identitas.get(i["kode"], "")) for i in katalog.IDENTITAS[6:]])
    return Bahan(data=data, catatan=_catatan(record.versi_katalog, katalog.VERSI, di_luar))
