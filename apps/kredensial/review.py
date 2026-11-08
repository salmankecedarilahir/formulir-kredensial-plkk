"""Review keseluruhan + prasyarat nilai kredensial (Tahap 7).

    susun_review                 ringkasan per bagian (Identitas, Legalitas, SDM, Sarpras, Aspek Lainnya)
                                 + hasil nilai keseluruhan (apps.scoring.kredensial)
    nilai_kredensial_final       True bila seluruh prasyarat terpenuhi (dipakai stepper)

Nilai SELALU dihitung ulang di server dari data tiap bagian setiap kali Review dibuka (deterministik);
tidak ada tabel/snapshot nilai keseluruhan di sini (snapshot dibuat saat export PDF resmi, Tahap 8:
apps/export_pdf/snapshot.py) dan status kredensial tidak diubah. Aturan tiap bagian
TIDAK ditulis ulang di sini: memakai aturan Tahap 2-6 (identitas `field_kosong`,
legalitas.validasi_jawaban, sdm/sarpras/aspek_lainnya services + apps.scoring).

Prasyarat hasil akhir FINAL:
  1-2. Identitas PLKK dan Identitas Pemilik lengkap.
  3.   Legalitas lengkap dan lolos aturan Tahap 3 pada tanggal acuan (8 butir terjawab; Ya pada
       Izin Operasional/SIP didukung dokumen terverifikasi yang masih berlaku). Legalitas TIDAK dinilai
       dengan angka dan tidak masuk 319.
  4-5. SDM: credential BARU (input jumlah): Rekap SIP Dokter sudah diunggah, seluruh jumlah dokter terisi,
       semua pilihan Ya/Tidak terjawab; credential LAMA: daftar dokter FINAL. Keduanya: tidak ada butir PERLU
       KONFIRMASI (dokter umum 0 atau 6), Nilai Aspek (a) final DAN sudah dicatat lewat "Simpan & Lanjutkan"
       (nilai tercatat sama dengan hasil hitung ulang, untuk daftar final yang sama bila credential lama).
       Credential baru TIDAK menunggu Verifikasi Tahap 1/2.
  6.   Sarpras: 42 butir terjawab, Nilai Aspek (b) final dan sudah dicatat (sama dengan hitung ulang).
  7.   Aspek Lainnya: 4 butir terjawab, Nilai Aspek (c) final dan sudah dicatat (sama dengan hitung ulang).
  8.   Tidak ada NEEDS_REVIEW pada aturan nilai yang dipakai.
Bila satu saja belum terpenuhi: hasil "BELUM SIAP DINILAI" + alasan; total/persentase/kategori tidak diisi.
"""

from dataclasses import dataclass, field

from apps.aspek_lainnya import katalog as katalog_lainnya
from apps.aspek_lainnya import services as lainnya_services
from apps.aspek_lainnya.models import AspekLainnya
from apps.documents.models import StatusDokumen
from apps.sarpras import katalog as katalog_sarpras
from apps.sarpras import services as sarpras_services
from apps.sarpras.models import AspekSarpras
from apps.scoring import kredensial as aturan
from apps.scoring import sdm as aturan_sdm
from apps.sdm import katalog as katalog_sdm
from apps.sdm import services as sdm_services
from apps.sdm.models import AspekSDM, DokterRekapSIP

from . import legalitas
from .models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK, JawabanLegalitas

STATUS_SIAP = "SIAP"
STATUS_BELUM_LENGKAP = "BELUM_LENGKAP"
STATUS_PERLU_KONFIRMASI = "NEEDS_REVIEW"

LABEL_STATUS = {
    STATUS_SIAP: "Lengkap",
    STATUS_BELUM_LENGKAP: "Belum lengkap",
    STATUS_PERLU_KONFIRMASI: "PERLU KONFIRMASI",
}

PESAN_BELUM_DICATAT = (
    "Nilai Aspek {kode} belum dicatat atau sudah berubah sejak terakhir disimpan. "
    "Buka halaman {halaman} lalu pilih Simpan & Lanjutkan."
)


@dataclass
class BagianReview:
    kode: str  # sama dengan kode langkah stepper
    judul: str
    url_name: str
    status: str
    alasan: list = field(default_factory=list)  # prasyarat yang belum terpenuhi (menahan hasil akhir)
    peringatan: list = field(default_factory=list)  # informasi untuk admin (tidak menahan hasil akhir)
    ringkasan: list = field(default_factory=list)  # [(label, nilai)]
    butir: list = field(default_factory=list)  # rincian butir (Legalitas, Aspek Lainnya)
    nilai: int | None = None  # Nilai Aspek a/b/c bila bagian SIAP; None = belum final (bukan 0)
    komponen: aturan.KomponenNilai | None = None  # baris a/b/c pada tabel penilaian akhir
    # Data tersimpan yang DINILAI Review (kode jawaban/isian apa adanya) + hasil aturan nilai bagian itu.
    # Dipakai snapshot export PDF (Tahap 8) agar dokumen akhir memakai data yang sama persis.
    data: dict = field(default_factory=dict)
    evaluasi: object = None

    @property
    def siap(self):
        return self.status == STATUS_SIAP

    @property
    def label_status(self):
        return LABEL_STATUS[self.status]


@dataclass
class Review:
    bagian: list
    hasil: aturan.HasilNilaiKredensial

    @property
    def per_kode(self):
        return {b.kode: b for b in self.bagian}


def _status(alasan, perlu_konfirmasi=False):
    if perlu_konfirmasi:
        return STATUS_PERLU_KONFIRMASI
    return STATUS_BELUM_LENGKAP if alasan else STATUS_SIAP


# ---------------------------------------------------------------------------
# A. Identitas
# ---------------------------------------------------------------------------


# Isian identitas yang disalin ke data Review (urutan formulir). "Nama" PLKK = snapshot Kredensial.
_FIELD_IDENTITAS_PLKK = (
    "alamat",
    "kode_pos",
    "nomor_telepon",
    "email",
    "npwp",
    "jenis",
    "status_kepemilikan",
    "nama_dokter_penanggung_jawab",
    "nomor_telepon_dokter_penanggung_jawab",
)
_FIELD_IDENTITAS_PEMILIK = ("nama_pemilik_pimpinan", "nomor_telepon", "email")


def _label_field(model, nama):
    return str(model._meta.get_field(nama).verbose_name)


def _review_identitas(kredensial):
    plkk = getattr(kredensial, "identitas_plkk", None) or IdentitasPLKK(kredensial=kredensial)
    pemilik = getattr(kredensial, "identitas_pemilik", None) or IdentitasPemilik(kredensial=kredensial)
    alasan = []
    kosong_plkk = plkk.field_kosong()
    kosong_pemilik = pemilik.field_kosong()
    if kosong_plkk:
        alasan.append("Identitas PLKK belum lengkap: " + ", ".join(_label_field(IdentitasPLKK, n) for n in kosong_plkk) + ".")
    if kosong_pemilik:
        alasan.append(
            "Identitas Pemilik belum lengkap: " + ", ".join(_label_field(IdentitasPemilik, n) for n in kosong_pemilik) + "."
        )
    return BagianReview(
        kode="identitas",
        judul="Identitas",
        url_name="kredensial:identitas",
        status=_status(alasan),
        alasan=alasan,
        data={
            "plkk": {nama: getattr(plkk, nama) for nama in _FIELD_IDENTITAS_PLKK},
            "pemilik": {nama: getattr(pemilik, nama) for nama in _FIELD_IDENTITAS_PEMILIK},
            "pengesahan": plkk.data_pengesahan(),
        },
        ringkasan=[
            ("Nama PLKK", kredensial.nama_faskes_snapshot),
            ("Kode Faskes", kredensial.kode_faskes_snapshot),
            ("Alamat", plkk.alamat or "-"),
            ("Jenis", plkk.get_jenis_display() or "-"),
            ("Status Kepemilikan", plkk.get_status_kepemilikan_display() or "-"),
            ("Dokter penanggung jawab", plkk.nama_dokter_penanggung_jawab or "-"),
            ("Identitas PLKK", "Lengkap" if not kosong_plkk else f"Belum lengkap ({len(kosong_plkk)} isian kosong)"),
            *[(_label_field(IdentitasPLKK, name), getattr(plkk, name) or "Belum diisi")
              for name in IdentitasPLKK.FIELD_PENGESAHAN],
            ("Jabatan Kepala Kantor Cabang", "Kepala"),
            ("Nama Pemilik/Pimpinan", pemilik.nama_pemilik_pimpinan or "-"),
            ("Identitas Pemilik", "Lengkap" if not kosong_pemilik else f"Belum lengkap ({len(kosong_pemilik)} isian kosong)"),
        ],
    )


# ---------------------------------------------------------------------------
# B. Legalitas (prasyarat, tanpa nilai angka)
# ---------------------------------------------------------------------------


def _peringatan_dokumen(evaluasi, tanggal_acuan, *, sip_rekap=False):
    """Dokumen legalitas yang belum terverifikasi. Bukti NPWP/BPJS (tanpa verifikasi) dan SIP yang dinilai lewat Rekap
    SIP Dokter tidak diperingatkan per dokumen."""
    peringatan = []
    for nama, hasil in evaluasi.items():
        if nama in legalitas.JENIS_BUKTI_BUTIR or (sip_rekap and nama == legalitas.BUTIR_SIP):
            continue
        label = AspekLegalitas.label_item(nama)
        for dokumen in hasil.dokumen:
            status = dokumen.status_dokumen(tanggal_acuan)
            if status == StatusDokumen.VERIFIED:
                continue
            teks = f"{label}: dokumen \"{dokumen.nama_file_asli}\" berstatus {status.label}"
            if status == StatusDokumen.EXPIRED:
                teks += f" (berlaku sampai {dokumen.verifikasi_terakhir.tanggal_berakhir.strftime('%d-%m-%Y')})"
            peringatan.append(teks + ".")
    return peringatan


def _review_legalitas(kredensial, tanggal_acuan):
    aspek = getattr(kredensial, "aspek_legalitas", None) or AspekLegalitas(kredensial=kredensial)
    evaluasi = legalitas.evaluasi_dokumen(kredensial, tanggal_acuan=tanggal_acuan)
    jawaban = aspek.jawaban()
    errors = legalitas.validasi_jawaban(jawaban, kredensial, lengkap=True, tanggal_acuan=tanggal_acuan, evaluasi=evaluasi)
    belum = aspek.belum_dijawab()

    alasan = []
    if belum:
        alasan.append(f"Legalitas: {len(belum)} dari {len(aspek.ITEM)} butir belum dijawab.")
    butir = []
    for nomor, nama in enumerate(aspek.ITEM, start=1):
        label = AspekLegalitas.label_item(nama)
        pesan = [] if nama in belum else errors.get(nama, [])
        for p in pesan:
            alasan.append(f"Legalitas butir {nomor} ({label}): {p}")
        hasil = evaluasi.get(nama)
        butir.append(
            {
                "nomor": nomor,
                "label": label,
                "jawaban": getattr(aspek, f"get_{nama}_display")(),
                "dijawab": nama not in belum,
                "valid": not errors.get(nama),
                "keterangan": hasil.pesan if hasil else "",
            }
        )
    jumlah_ya = sum(v == JawabanLegalitas.YA for v in jawaban.values())
    jumlah_tidak = sum(v == JawabanLegalitas.TIDAK for v in jawaban.values())
    return BagianReview(
        kode="legalitas",
        judul="Aspek Legalitas",
        url_name="kredensial:legalitas",
        status=_status(alasan),
        alasan=alasan,
        peringatan=_peringatan_dokumen(evaluasi, tanggal_acuan, sip_rekap=legalitas.memakai_rekap_sip(kredensial)),
        data={"jawaban": jawaban},
        evaluasi=evaluasi,
        ringkasan=[
            ("Butir terjawab", f"{len(aspek.ITEM) - len(belum)} / {len(aspek.ITEM)}"),
            ("Ya", jumlah_ya),
            ("Tidak", jumlah_tidak),
            ("Legalitas lengkap & valid", "Ya" if not alasan else "Belum"),
        ],
        butir=butir,
    )


# ---------------------------------------------------------------------------
# C. SDM (a)
# ---------------------------------------------------------------------------


def _teks_jumlah(nilai):
    return "Belum diisi" if nilai is None else nilai


def _review_sdm(kredensial):
    aspek = (
        AspekSDM.objects.filter(kredensial=kredensial).select_related("daftar_final").first()
        or AspekSDM(kredensial=kredensial)
    )
    baru = not aspek.memakai_daftar_dokter  # credential baru: Rekap SIP + jumlah (tanpa Verifikasi Tahap 1/2)
    ringkasan = sdm_services.ringkasan_final(aspek)
    hasil = sdm_services.evaluasi_sdm(kredensial, aspek=aspek, ringkasan=ringkasan)
    errors = sdm_services.validasi_jawaban(aspek.jawaban(), kredensial, lengkap=True, aspek=aspek)

    perlu_konfirmasi = [b for b in hasil.butir if b.status == aturan_sdm.STATUS_PERLU_KONFIRMASI]
    # Redaksi netral untuk dokter umum (tanpa angka batas/alasan penilaian); kondisi PERLU KONFIRMASI tidak berubah.
    alasan = [
        f"SDM PERLU KONFIRMASI: {sdm_services.PESAN_JUMLAH_UMUM_KONFIRMASI}"
        if b.kode == "jumlah_dokter_umum"
        else f"SDM PERLU KONFIRMASI: {b.keterangan}."
        for b in perlu_konfirmasi
    ]
    sudah = {sdm_services.PESAN_JUMLAH_UMUM_KONFIRMASI}
    alasan += [f"SDM: {p}" for p in errors.get("__all__", []) if p not in sudah]
    if baru:
        jumlah_kosong = [n for n in katalog_sdm.FIELD_JUMLAH if n in errors]
        if jumlah_kosong:
            alasan.append(f"SDM: {len(jumlah_kosong)} dari {len(katalog_sdm.FIELD_JUMLAH)} jumlah dokter belum diisi.")
    belum_manual = [n for n in aspek.ITEM if n in errors and n in aspek.belum_dijawab()]
    if belum_manual:
        alasan.append(f"SDM: {len(belum_manual)} dari {len(aspek.ITEM)} pilihan tenaga kesehatan/tenaga lainnya/sertifikasi belum dijawab.")
    tanpa_bukti = [n for n in aspek.ITEM if n in errors and n not in aspek.belum_dijawab()]
    if tanpa_bukti:
        alasan.append(f"SDM: {len(tanpa_bukti)} sertifikasi dijawab Ya tetapi file sertifikatnya belum diupload.")
    if not alasan and not hasil.final:  # penjaga: status lain yang tidak final
        alasan.append("Nilai Aspek SDM (a) belum final.")
    if not alasan and (aspek.nilai_aspek_a != hasil.nilai_aspek or aspek.daftar_final_dinilai_id != aspek.daftar_final_id):
        alasan.append(PESAN_BELUM_DICATAT.format(kode="SDM (a)", halaman="SDM"))

    status = _status(alasan, perlu_konfirmasi=bool(perlu_konfirmasi))
    rekap = sdm_services.rekap_sip_current(kredensial) if baru and aspek.pk else None
    if baru:
        jumlah_baris = DokterRekapSIP.objects.filter(kredensial=kredensial).count() if aspek.pk else 0
        if jumlah_baris:
            teks_rekap = f"{jumlah_baris} dokter, {'dikonfirmasi' if aspek.rekap_dikonfirmasi_pada else 'belum dikonfirmasi'}"
        else:
            teks_rekap = f"Sudah diunggah ({rekap.nama_file_asli})" if rekap else "Belum ada"
        items = [("Rekap SIP Dokter", teks_rekap)]
        items += [
            ("Dokter umum", _teks_jumlah(ringkasan["dokter_umum"])),
            ("Dokter spesialis (semua)", _teks_jumlah(ringkasan["dokter_spesialis"])),
            (
                "Kategori spesialis resmi yang ada",
                f"{sum(1 for j in ringkasan['per_spesialisasi'].values() if j)} / {len(katalog_sdm.KODE_SPESIALISASI_RESMI)}",
            ),
            ("Total dokter", _teks_jumlah(ringkasan["total"])),
        ]
    else:
        items = [("Daftar dokter aktif", aspek.status_daftar_dokter.label)]
        if ringkasan:
            items += [
                ("Dokter umum", ringkasan["dokter_umum"]),
                ("Dokter spesialis (semua)", ringkasan["dokter_spesialis"]),
                ("Dokter spesialis kategori resmi", sum(ringkasan["per_spesialisasi"].values())),
                (
                    "Kategori spesialis resmi yang ada",
                    f"{sum(1 for j in ringkasan['per_spesialisasi'].values() if j)} / {len(katalog_sdm.KODE_SPESIALISASI_RESMI)}",
                ),
                ("Total dokter aktif", ringkasan["total"]),
            ]
    items.append(("Pilihan manual terjawab", f"{len(aspek.ITEM) - len(aspek.belum_dijawab())} / {len(aspek.ITEM)}"))
    return BagianReview(
        kode="sdm",
        judul="Aspek Sumber Daya Manusia",
        url_name="sdm:sdm",
        status=status,
        alasan=alasan,
        ringkasan=items,
        nilai=hasil.nilai_aspek if status == STATUS_SIAP else None,
        data={
            "jawaban": aspek.jawaban(),
            "ringkasan": ringkasan,
            "daftar_final_id": aspek.daftar_final_id,
            "mode_input": "JUMLAH" if baru else "DAFTAR_DOKTER",
            "rekap_sip": {"id": rekap.pk, "nama_file": rekap.nama_file_asli, "sha256": rekap.sha256} if rekap else None,
        },
        evaluasi=hasil,
    )


# ---------------------------------------------------------------------------
# D. Sarana dan Prasarana (b)
# ---------------------------------------------------------------------------


def _review_sarpras(kredensial):
    aspek = AspekSarpras.objects.filter(kredensial=kredensial).first() or AspekSarpras(kredensial=kredensial)
    hasil = sarpras_services.evaluasi_sarpras(aspek=aspek)
    belum = aspek.belum_dijawab()
    errors = sarpras_services.validasi_jawaban(aspek.jawaban(), lengkap=True)

    perlu_konfirmasi = [b for b in hasil.butir if b.status == aturan_sdm.STATUS_PERLU_KONFIRMASI]
    alasan = [f"Sarana dan Prasarana PERLU KONFIRMASI: {b.keterangan}." for b in perlu_konfirmasi]
    if belum:
        alasan.append(f"Sarana dan Prasarana: {len(belum)} dari {len(katalog_sarpras.ITEM)} butir belum dijawab.")
    if errors and not alasan:  # penjaga: kode jawaban tidak sah (seharusnya sudah dicegah form + CHECK database)
        alasan.append("Sarana dan Prasarana: terdapat jawaban yang tidak valid.")
    if not alasan and not hasil.final:
        alasan.append("Nilai Aspek Sarana dan Prasarana (b) belum final.")
    if not alasan and aspek.nilai_aspek_b != hasil.nilai_aspek:
        alasan.append(PESAN_BELUM_DICATAT.format(kode="Sarana dan Prasarana (b)", halaman="Sarana & Prasarana"))

    status = _status(alasan, perlu_konfirmasi=bool(perlu_konfirmasi))
    items = [("Butir terjawab", f"{len(katalog_sarpras.ITEM) - len(belum)} / {len(katalog_sarpras.ITEM)}")]
    items += [
        (k.label, f"{k.nilai if k.nilai is not None else '-'} / {k.nilai_maks}") for k in hasil.kelompok
    ]
    return BagianReview(
        kode="sarana",
        judul="Aspek Sarana dan Prasarana",
        url_name="sarpras:sarpras",
        status=status,
        alasan=alasan,
        ringkasan=items,
        nilai=hasil.nilai_aspek if status == STATUS_SIAP else None,
        data={"jawaban": aspek.jawaban()},
        evaluasi=hasil,
    )


# ---------------------------------------------------------------------------
# E. Aspek Lainnya (c)
# ---------------------------------------------------------------------------


def _review_lainnya(kredensial):
    aspek = AspekLainnya.objects.filter(kredensial=kredensial).first() or AspekLainnya(kredensial=kredensial)
    hasil = lainnya_services.evaluasi_aspek_lainnya(aspek=aspek)
    belum = aspek.belum_dijawab()
    errors = lainnya_services.validasi_jawaban(aspek.jawaban(), lengkap=True)

    perlu_konfirmasi = [b for b in hasil.butir if b.status == aturan_sdm.STATUS_PERLU_KONFIRMASI]
    alasan = [f"Aspek Lainnya PERLU KONFIRMASI: {b.keterangan}." for b in perlu_konfirmasi]
    if belum:
        alasan.append(f"Aspek Lainnya: {len(belum)} dari {len(katalog_lainnya.ITEM)} butir belum dijawab.")
    if errors and not alasan:
        alasan.append("Aspek Lainnya: terdapat jawaban yang tidak valid.")
    if not alasan and not hasil.final:
        alasan.append("Nilai Aspek Lainnya (c) belum final.")
    if not alasan and aspek.nilai_aspek_c != hasil.nilai_aspek:
        alasan.append(PESAN_BELUM_DICATAT.format(kode="Lainnya (c)", halaman="Aspek Lainnya"))

    status = _status(alasan, perlu_konfirmasi=bool(perlu_konfirmasi))
    return BagianReview(
        kode="lainnya",
        judul="Aspek Lainnya",
        url_name="aspek_lainnya:aspek_lainnya",
        status=status,
        alasan=alasan,
        ringkasan=[("Butir terjawab", f"{len(katalog_lainnya.ITEM) - len(belum)} / {len(katalog_lainnya.ITEM)}")],
        butir=[
            {"label": b.label, "jawaban": b.keterangan if b.nilai is not None else "Belum dijawab", "nilai": b.nilai}
            for b in hasil.butir
        ],
        nilai=hasil.nilai_aspek if status == STATUS_SIAP else None,
        data={"jawaban": aspek.jawaban()},
        evaluasi=hasil,
    )


# ---------------------------------------------------------------------------
# Review keseluruhan
# ---------------------------------------------------------------------------


def susun_review(kredensial, *, tanggal_acuan=None):
    """Review keseluruhan untuk satu kredensial (objek dari URL). Tidak menulis ke database."""
    identitas = _review_identitas(kredensial)
    legal = _review_legalitas(kredensial, tanggal_acuan)
    sdm = _review_sdm(kredensial)
    sarpras = _review_sarpras(kredensial)
    lainnya = _review_lainnya(kredensial)
    bagian = [identitas, legal, sdm, sarpras, lainnya]

    # Nilai a/b/c hanya diteruskan bila bagiannya SIAP; selain itu None (bukan 0).
    hasil = aturan.hitung_nilai_kredensial(
        a=sdm.nilai,
        b=sarpras.nilai,
        c=lainnya.nilai,
        alasan_belum_siap=[a for b in bagian for a in b.alasan],
    )
    for b, k in zip((sdm, sarpras, lainnya), hasil.komponen):
        b.komponen = k
    return Review(bagian=bagian, hasil=hasil)


def nilai_kredensial_final(kredensial, *, tanggal_acuan=None):
    """True bila seluruh prasyarat terpenuhi dan nilai kredensial dapat ditampilkan sebagai FINAL."""
    return susun_review(kredensial, tanggal_acuan=tanggal_acuan).hasil.is_final
