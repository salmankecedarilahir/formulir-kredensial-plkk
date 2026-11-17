"""Query statistik dan daftar dashboard monitoring. HANYA BACA: tidak ada save/update/delete di modul ini.

Sumber data (tidak ada tabel baru untuk data kredensial):
- `Kredensial`      : RS, Pratama, dan Faskes Baru (satu baris = satu pengajuan; `versi` = nomor pengajuan).
- `KredensialPLKB`  : PLKB (satu baris = satu pengajuan; `nomor_pengajuan`).

Kategori JENIS (saling lepas, jumlahnya = total pengajuan):
- FASKES_BARU : Kredensial.dasar_formulir = FASKES_BARU (faskes tidak ada di master; formulirnya RS atau Pratama pilihan pengguna)
- PRATAMA     : jenis_formulir = PRATAMA dan bukan faskes baru
- RS          : jenis_formulir = RS dan bukan faskes baru
- PLKB        : KredensialPLKB

Duplikasi:
- TOTAL PENGAJUAN = jumlah baris (pengajuan ulang ikut dihitung).
- FASKES UNIK     = COUNT(DISTINCT faskes_id) pada Kredensial (satu faskes dengan 5 pengajuan = 1) dan COUNT(DISTINCT kantor,
  nama_kunci) pada PLKB (PLKB bukan Faskes; kuncinya sama dengan aturan duplikat PLKB). Dihitung langsung dari baris, bukan
  dengan menjumlahkan angka per kategori: satu faskes dapat punya pengajuan di dua kategori, sehingga jumlah per kategori
  boleh lebih besar daripada angka unik keseluruhan.
- PENGAJUAN ULANG = pengajuan bernomor > 1.

Wilayah demo fiktif (`seed_demo`) tidak dihitung, sama seperti statistik dashboard utama.
Draft yang di-soft-delete lewat Hapus Draft (apps.monitoring.draft) dikecualikan dari daftar dan statistik aktif; tab Draft Dihapus
menampilkannya terpisah. Data pribadi (email, nomor identitas, isi dokumen, PDF) tidak pernah dibaca modul ini.
"""

import uuid
from dataclasses import dataclass

from django.core.paginator import Paginator
from django.db.models import Case, CharField, Count, F, Q, Value, When
from django.db.models.functions import Cast, Coalesce

from apps.faskes.klasifikasi import DASAR_FASKES_BARU, FORMULIR_PRATAMA, FORMULIR_RS
from apps.faskes.models import NAMA_WILAYAH_DEMO
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.plkb.models import KredensialPLKB

K_RS, K_PRATAMA, K_FASKES_BARU, K_PLKB = "RS", "PRATAMA", "FASKES_BARU", "PLKB"
LABEL_KATEGORI = {K_RS: "RS", K_PRATAMA: "Pratama", K_FASKES_BARU: "Faskes Baru", K_PLKB: "PLKB"}
PILIHAN_KATEGORI = list(LABEL_KATEGORI.items())
LABEL_STATUS = dict(StatusKredensial.choices)
LABEL_FORMULIR = {FORMULIR_RS: "Formulir RS", FORMULIR_PRATAMA: "Formulir Pratama", "PLKB": "Formulir PLKB"}
HALAMAN_UKURAN = 50

KOLOM = ["m_sumber", "m_kategori", "m_id", "m_nama", "m_kode", "m_wilayah", "m_kantor", "m_formulir", "m_periode",
         "m_nomor", "m_status", "m_dibuat", "m_diubah"]


@dataclass(frozen=True)
class Filter:
    q: str = ""
    wilayah: int = None
    kantor: int = None
    jenis: str = ""
    periode: int = None
    status: str = ""


def _teks(nilai=""):
    return Value(nilai, output_field=CharField())


def _kategori_kredensial():
    return Case(
        When(dasar_formulir=DASAR_FASKES_BARU, then=_teks(K_FASKES_BARU)),
        When(jenis_formulir=FORMULIR_PRATAMA, then=_teks(K_PRATAMA)),
        default=_teks(K_RS),
        output_field=CharField(),
    )


def _status_plkb():
    """Sama dengan KredensialPLKB.status (properti Python), dihitung di database agar dapat difilter dan di-union."""
    return Case(
        When(selesai=True, then=_teks(StatusKredensial.READY_FOR_EXPORT)),
        When(revisi__gt=0, then=_teks(StatusKredensial.IN_PROGRESS)),
        default=_teks(StatusKredensial.DRAFT),
        output_field=CharField(),
    )


def _dasar(dihapus=False):
    """Pengajuan AKTIF (bawaan) atau yang di-soft-delete lewat Hapus Draft (`dihapus=True`). Keduanya tanpa wilayah demo."""
    from .draft import kredensial_aktif, kredensial_dihapus, plkb_aktif, plkb_dihapus

    kredensial = Kredensial.objects.exclude(faskes__wilayah__nama__iexact=NAMA_WILAYAH_DEMO)
    plkb = KredensialPLKB.objects.exclude(wilayah__nama__iexact=NAMA_WILAYAH_DEMO)
    if dihapus:
        return kredensial_dihapus(kredensial), plkb_dihapus(plkb)
    return kredensial_aktif(kredensial), plkb_aktif(plkb)


def terapkan_filter(kredensial, plkb, f):
    """Kembalikan (qs_kredensial, qs_plkb) yang sudah difilter. Semua nilai lewat ORM terparameter."""
    if f.wilayah:
        kredensial, plkb = kredensial.filter(faskes__wilayah_id=f.wilayah), plkb.filter(wilayah_id=f.wilayah)
    if f.kantor:
        kredensial, plkb = kredensial.filter(faskes__kantor_id=f.kantor), plkb.filter(kantor_id=f.kantor)
    if f.periode:
        kredensial, plkb = kredensial.filter(periode=f.periode), plkb.filter(periode=f.periode)
    if f.q:
        kredensial = kredensial.filter(
            Q(nama_faskes_snapshot__icontains=f.q) | Q(kode_faskes_snapshot__icontains=f.q) | Q(faskes__kantor__nama__icontains=f.q)
        )
        plkb = plkb.filter(Q(nama__icontains=f.q) | Q(kantor_snapshot__icontains=f.q))
    if f.status:
        kredensial = kredensial.filter(status=f.status)
        plkb = plkb.annotate(m_status_f=_status_plkb()).filter(m_status_f=f.status)
    if f.jenis:
        if f.jenis == K_PLKB:
            kredensial = kredensial.none()
        else:
            plkb = plkb.none()
            kredensial = kredensial.annotate(m_kategori_f=_kategori_kredensial()).filter(m_kategori_f=f.jenis)
    return kredensial, plkb


def _baris_kredensial(qs):
    return qs.order_by().annotate(  # order_by() kosong: anggota UNION tidak boleh membawa Meta.ordering
        m_sumber=_teks("KREDENSIAL"), m_kategori=_kategori_kredensial(), m_id=Cast("pk", CharField()),
        m_nama=F("nama_faskes_snapshot"), m_kode=F("kode_faskes_snapshot"), m_wilayah=F("wilayah_snapshot"),
        m_kantor=Coalesce(F("faskes__kantor__nama"), _teks("")), m_formulir=F("jenis_formulir"), m_periode=F("periode"),
        m_nomor=F("versi"), m_status=F("status"), m_dibuat=F("created_at"), m_diubah=F("updated_at"),
    ).values(*KOLOM)


def _baris_plkb(qs):
    return qs.order_by().annotate(
        m_sumber=_teks("PLKB"), m_kategori=_teks(K_PLKB), m_id=Cast("id", CharField()), m_nama=F("nama"), m_kode=_teks(""),
        m_wilayah=F("wilayah_snapshot"), m_kantor=F("kantor_snapshot"), m_formulir=_teks("PLKB"), m_periode=F("periode"),
        m_nomor=F("nomor_pengajuan"), m_status=_status_plkb(), m_dibuat=F("created_at"), m_diubah=F("updated_at"),
    ).values(*KOLOM)


def daftar(kredensial, plkb):
    """Gabungan baris kedua sumber, terbaru dulu (urutan stabil untuk pagination)."""
    return _baris_kredensial(kredensial).union(_baris_plkb(plkb), all=True).order_by("-m_dibuat", "m_sumber", "m_id")


def statistik(kredensial, plkb):
    """Ringkasan atas data yang SUDAH difilter (kartu, rincian per jenis, status)."""
    total_k, total_p = kredensial.count(), plkb.count()
    ulang_k = kredensial.filter(versi__gt=1).count()
    ulang_p = plkb.filter(nomor_pengajuan__gt=1).count()
    faskes_unik = kredensial.order_by().values("faskes_id").distinct().count()
    plkb_unik = plkb.order_by().values("kantor_id", "nama_kunci").distinct().count()

    per_kategori = {k: {"pengajuan": 0, "unik": 0, "ulang": 0} for k in LABEL_KATEGORI}
    for baris in (
        kredensial.annotate(m_kat=_kategori_kredensial()).order_by().values("m_kat")
        .annotate(n=Count("pk"), u=Count("faskes_id", distinct=True), ulang=Count("pk", filter=Q(versi__gt=1)))
    ):
        per_kategori[baris["m_kat"]] = {"pengajuan": baris["n"], "unik": baris["u"], "ulang": baris["ulang"]}
    per_kategori[K_PLKB] = {"pengajuan": total_p, "unik": plkb_unik, "ulang": ulang_p}

    per_status = {kode: 0 for kode, _ in StatusKredensial.choices}
    for baris in kredensial.values("status").annotate(n=Count("pk")).order_by():
        per_status[baris["status"]] = per_status.get(baris["status"], 0) + baris["n"]
    for baris in plkb.annotate(m_st=_status_plkb()).values("m_st").annotate(n=Count("pk")).order_by():
        per_status[baris["m_st"]] = per_status.get(baris["m_st"], 0) + baris["n"]

    return {
        "faskes_unik": faskes_unik,
        "plkb_unik": plkb_unik,
        "entitas_unik": faskes_unik + plkb_unik,
        "total_pengajuan": total_k + total_p,
        "pengajuan_ulang": ulang_k + ulang_p,
        "per_kategori": [(k, LABEL_KATEGORI[k], per_kategori[k]) for k in LABEL_KATEGORI],
        "per_status": [(kode, LABEL_STATUS[kode], per_status.get(kode, 0)) for kode, _ in StatusKredensial.choices],
    }


def _terakhir_disimpan(ids_kredensial):
    """{id kredensial: waktu perubahan terakhir isian formulir}: terbaru dari baris kredensial dan semua bagian isiannya.

    Dihitung HANYA untuk baris pada halaman yang ditampilkan (satu query per tabel isian), bukan untuk seluruh data.
    """
    if not ids_kredensial:
        return {}
    from apps.aspek_lainnya.models import AspekLainnya
    from apps.kredensial.models import AspekLegalitas, IdentitasPemilik, IdentitasPLKK
    from apps.pratama.models import FormulirPratama
    from apps.sarpras.models import AspekSarpras
    from apps.sdm.models import AspekSDM

    hasil = {}
    for model in (IdentitasPLKK, IdentitasPemilik, AspekLegalitas, AspekSDM, AspekSarpras, AspekLainnya, FormulirPratama):
        for kredensial_id, waktu in model.objects.filter(kredensial_id__in=ids_kredensial).values_list("kredensial_id", "updated_at"):
            if waktu and (kredensial_id not in hasil or waktu > hasil[kredensial_id]):
                hasil[kredensial_id] = waktu
    return hasil


def _info_penghapusan(baris):
    """{(sumber, id): DraftDihapus} untuk baris halaman yang ditampilkan (tab Draft Dihapus)."""
    from .models import DraftDihapus

    ids_k = [int(b["m_id"]) for b in baris if b["m_sumber"] == "KREDENSIAL"]
    ids_p = [b["m_id"] for b in baris if b["m_sumber"] == "PLKB"]
    hasil = {}
    for d in DraftDihapus.objects.filter(Q(kredensial_id__in=ids_k) | Q(plkb_id__in=ids_p)).select_related("dihapus_oleh"):
        kunci = ("KREDENSIAL", str(d.kredensial_id)) if d.kredensial_id else ("PLKB", d.plkb_id.hex)
        hasil[kunci] = d
    return hasil


def halaman(kredensial, plkb, nomor, *, dihapus=False):
    """Halaman daftar (50 baris) + baris yang sudah diperkaya (label, ID tampil, terakhir disimpan, info penghapusan)."""
    paginator = Paginator(daftar(kredensial, plkb), HALAMAN_UKURAN)
    page = paginator.get_page(nomor)
    baris = list(page.object_list)
    terakhir = _terakhir_disimpan([int(b["m_id"]) for b in baris if b["m_sumber"] == "KREDENSIAL"])
    info = _info_penghapusan(baris) if dihapus else {}
    for b in baris:
        plkb_ = b["m_sumber"] == "PLKB"
        b["id_tampil"] = f"PLKB-{b['m_id'].replace('-', '')[:8]}" if plkb_ else f"#{b['m_id']}"
        b["sumber_url"] = "plkb" if plkb_ else "kredensial"
        b["id_url"] = str(uuid.UUID(b["m_id"])) if plkb_ else b["m_id"]  # bentuk UUID baku (SQLite dan PostgreSQL sama)
        b["kategori_label"] = LABEL_KATEGORI[b["m_kategori"]]
        b["formulir_label"] = LABEL_FORMULIR.get(b["m_formulir"], b["m_formulir"])
        b["status_label"] = LABEL_STATUS.get(b["m_status"], b["m_status"])
        b["ulang"] = b["m_nomor"] > 1
        b["bisa_dihapus"] = not dihapus and b["m_status"] == StatusKredensial.DRAFT
        b["terakhir_disimpan"] = b["m_diubah"] if plkb_ else max(b["m_diubah"], terakhir.get(int(b["m_id"]), b["m_diubah"]))
        penanda = info.get(("PLKB", uuid.UUID(b["m_id"]).hex) if plkb_ else ("KREDENSIAL", b["m_id"]))
        if penanda is not None:
            b["dihapus_pada"] = penanda.dihapus_pada
            b["dihapus_oleh"] = penanda.dihapus_oleh.get_username() if penanda.dihapus_oleh else "-"
            b["alasan"] = penanda.alasan
    return page, baris


def ambil(f, nomor_halaman, *, tab_dihapus=False):
    """Titik masuk untuk view: (statistik, page, baris) untuk filter `f`.

    Statistik SELALU atas pengajuan aktif (draft yang dihapus tidak dihitung), ditambah jumlah draft dihapus dan total tercatat
    (aktif + dihapus) agar angka historis tetap dapat direkonsiliasi. Daftar mengikuti tab yang dipilih.
    """
    kredensial, plkb = terapkan_filter(*_dasar(), f)
    hapus_k, hapus_p = terapkan_filter(*_dasar(dihapus=True), f)
    stat = statistik(kredensial, plkb)
    stat["draft_dihapus"] = hapus_k.count() + hapus_p.count()
    stat["total_tercatat"] = stat["total_pengajuan"] + stat["draft_dihapus"]
    if tab_dihapus:
        page, baris = halaman(hapus_k, hapus_p, nomor_halaman, dihapus=True)
    else:
        page, baris = halaman(kredensial, plkb, nomor_halaman)
    return stat, page, baris
