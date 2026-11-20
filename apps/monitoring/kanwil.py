"""Rekap bertingkat NASIONAL -> KANWIL -> KANTOR CABANG untuk dashboard monitoring. HANYA BACA.

Pemetaan (tanpa tabel/kolom baru, tanpa mengubah data historis):
- Kanwil = `Wilayah` (master; tanpa wilayah demo fiktif, sama dengan statistik nasional).
- RS / Pratama / Faskes Baru (`Kredensial`): Kanwil = `faskes.wilayah`, Kantor Cabang = `faskes.kantor` (relasi master saat ini,
  sama dengan filter Wilayah/Kantor cabang dashboard). Faskes Baru selalu terikat ke satu Kantor Cabang (CHECK constraint).
- PLKB (`KredensialPLKB`): Kanwil = `wilayah`, Kantor Cabang = `kantor` (dipilih saat pengajuan dibuat).

Data yang TIDAK DAPAT dipetakan ke Kantor Cabang tetap dihitung pada Kanwil-nya, di baris terpisah "Belum terpetakan ke Kantor
Cabang", agar jumlah semua cabang + baris itu = total Kanwil:
- faskes lama tanpa Kantor Cabang (`faskes.kantor` kosong: faskes tidak ada di master terbaru), atau
- Kantor Cabang yang berada di Kanwil lain daripada Kanwil faskes/PLKB-nya (data tidak konsisten).
Kanwil selalu terpetakan (foreign key wajib); selisih total nasional - jumlah semua Kanwil tetap dihitung dan ditampilkan.

Aturan hitung = statistik nasional (apps.monitoring.queries): setiap pengajuan dihitung (pengajuan ulang = pengajuan baru), faskes
unik = DISTINCT faskes, PLKB unik = DISTINCT (kantor, nama_kunci), draft yang di-soft-delete tidak dihitung pada angka aktif tetapi
dicatat di kolom "Draft dihapus". Semua angka per Kanwil dan per cabang berasal dari SATU agregasi GROUP BY (Kanwil, Kantor
Cabang) per sumber, sehingga tidak ada query per baris (N+1) dan rekonsiliasi antartingkat terjamin oleh konstruksi; test
membandingkannya dengan statistik nasional yang dihitung terpisah.
"""

from dataclasses import dataclass, field, replace

from django.db.models import Count, F, Q

from apps.faskes.models import KantorCabang, Wilayah
from apps.kredensial.models import StatusKredensial

from . import queries

BELUM_TERPETAKAN = "belum-terpetakan"
LABEL_BELUM_TERPETAKAN = "Belum terpetakan ke Kantor Cabang"
URUT_JUMLAH, URUT_NAMA = "jumlah", "nama"
MAKS_ID = 2_147_483_647  # batas kolom integer PostgreSQL: ID di URL di atas ini pasti tidak ada (404, bukan galat database)

STATUS = [kode for kode, _ in StatusKredensial.choices]

# Status PLKB dihitung di database dengan aturan yang SAMA dengan queries._status_plkb / KredensialPLKB.status.
_Q_STATUS_PLKB = {
    StatusKredensial.READY_FOR_EXPORT: Q(selesai=True),
    StatusKredensial.IN_PROGRESS: Q(selesai=False, revisi__gt=0),
    StatusKredensial.DRAFT: Q(selesai=False, revisi=0),
}


@dataclass
class Angka:
    total: int = 0
    faskes_unik: int = 0
    plkb_unik: int = 0
    ulang: int = 0
    dihapus: int = 0
    status: dict = field(default_factory=lambda: {kode: 0 for kode in STATUS})

    @property
    def unik(self):
        return self.faskes_unik + self.plkb_unik

    @property
    def draft(self):
        return self.status[StatusKredensial.DRAFT]

    @property
    def per_status(self):
        """[(kode, label, jumlah)] berurutan seperti pilihan status."""
        return [(kode, queries.LABEL_STATUS[kode], self.status[kode]) for kode in STATUS]

    def tambah(self, lain):
        self.total += lain.total
        self.faskes_unik += lain.faskes_unik
        self.plkb_unik += lain.plkb_unik
        self.ulang += lain.ulang
        self.dihapus += lain.dihapus
        for kode in STATUS:
            self.status[kode] += lain.status[kode]
        return self


def id_sah(nilai):
    """ID dari URL (sudah lolos konverter <int:>) yang mungkin ada; selain itu None (view menjawab 404)."""
    return nilai if isinstance(nilai, int) and 0 < nilai <= MAKS_ID else None


# --- agregasi ----------------------------------------------------------------------------------------------------------------


def _kunci_cabang(wilayah_id, kantor_id, wilayah_kantor_id):
    """Kantor Cabang yang sah untuk baris ini, atau None bila tidak dapat dipetakan (kantor kosong / di Kanwil lain)."""
    return kantor_id if kantor_id is not None and wilayah_kantor_id == wilayah_id else None


def _kelompok(kredensial, plkb, hapus_k, hapus_p):
    """{(wilayah_id, kantor_id | None): Angka} dari empat query GROUP BY (aktif & dihapus, Kredensial & PLKB)."""
    hasil = {}

    def sel(w, k, kw):
        return hasil.setdefault((w, _kunci_cabang(w, k, kw)), Angka())

    status_k = {f"s_{kode}": Count("pk", filter=Q(status=kode)) for kode in STATUS}
    for b in (kredensial.order_by()
              .values(w=F("faskes__wilayah_id"), k=F("faskes__kantor_id"), kw=F("faskes__kantor__wilayah_id"))
              .annotate(n=Count("pk"), u=Count("faskes_id", distinct=True), ulang=Count("pk", filter=Q(versi__gt=1)), **status_k)):
        a = sel(b["w"], b["k"], b["kw"])
        a.total += b["n"]
        a.faskes_unik += b["u"]
        a.ulang += b["ulang"]
        for kode in STATUS:
            a.status[kode] += b[f"s_{kode}"]

    # PLKB unik = DISTINCT (kantor, nama_kunci): kantor ikut kunci kelompok, sehingga DISTINCT nama_kunci per kelompok sudah tepat.
    status_p = {f"s_{kode}": Count("pk", filter=q) for kode, q in _Q_STATUS_PLKB.items()}
    for b in (plkb.order_by()
              .values(w=F("wilayah_id"), k=F("kantor_id"), kw=F("kantor__wilayah_id"))
              .annotate(n=Count("pk"), u=Count("nama_kunci", distinct=True), ulang=Count("pk", filter=Q(nomor_pengajuan__gt=1)),
                        **status_p)):
        a = sel(b["w"], b["k"], b["kw"])
        a.total += b["n"]
        a.plkb_unik += b["u"]
        a.ulang += b["ulang"]
        for kode in _Q_STATUS_PLKB:
            a.status[kode] += b[f"s_{kode}"]

    for b in (hapus_k.order_by().values(w=F("faskes__wilayah_id"), k=F("faskes__kantor_id"), kw=F("faskes__kantor__wilayah_id"))
              .annotate(n=Count("pk"))):
        sel(b["w"], b["k"], b["kw"]).dihapus += b["n"]
    for b in hapus_p.order_by().values(w=F("wilayah_id"), k=F("kantor_id"), kw=F("kantor__wilayah_id")).annotate(n=Count("pk")):
        sel(b["w"], b["k"], b["kw"]).dihapus += b["n"]
    return hasil


def _basis(f, *, lokasi_dari_filter=False):
    """(aktif_k, aktif_p, hapus_k, hapus_p) untuk filter `f`, dengan himpunan dan filter yang SAMA dengan statistik nasional.

    Bawaan: Wilayah/Kantor cabang pada `f` diabaikan (halaman Kanwil/cabang membatasinya dari path URL).
    """
    if not lokasi_dari_filter:
        f = replace(f, wilayah=None, kantor=None)
    kredensial, plkb = queries.terapkan_filter(*queries._dasar(), f)
    hapus_k, hapus_p = queries.terapkan_filter(*queries._dasar(dihapus=True), f)
    return kredensial, plkb, hapus_k, hapus_p


def _batasi_wilayah(qs4, wilayah_id):
    k, p, hk, hp = qs4
    return (k.filter(faskes__wilayah_id=wilayah_id), p.filter(wilayah_id=wilayah_id),
            hk.filter(faskes__wilayah_id=wilayah_id), hp.filter(wilayah_id=wilayah_id))


def _batasi_cabang(qs4, wilayah_id, kantor_id):
    """Pengajuan pada cabang `kantor_id` di Kanwil `wilayah_id`; kantor_id None = baris yang belum terpetakan ke cabang."""
    k, p, hk, hp = _batasi_wilayah(qs4, wilayah_id)
    if kantor_id is None:
        q_k = Q(faskes__kantor__isnull=True) | ~Q(faskes__kantor__wilayah_id=wilayah_id)
        q_p = ~Q(kantor__wilayah_id=wilayah_id)
    else:
        q_k = Q(faskes__kantor_id=kantor_id, faskes__kantor__wilayah_id=wilayah_id)
        q_p = Q(kantor_id=kantor_id, kantor__wilayah_id=wilayah_id)
    return k.filter(q_k), p.filter(q_p), hk.filter(q_k), hp.filter(q_p)


def _urutkan(baris, urut):
    if urut == URUT_NAMA:
        return sorted(baris, key=lambda b: b["nama"].lower())
    return sorted(baris, key=lambda b: (-b["angka"].total, b["nama"].lower()))


def ringkas(stat, dihapus):
    """Angka dari statistik() (dihitung TERPISAH dari agregasi kelompok) untuk kartu dan rekonsiliasi."""
    a = Angka(total=stat["total_pengajuan"], faskes_unik=stat["faskes_unik"], plkb_unik=stat["plkb_unik"],
              ulang=stat["pengajuan_ulang"], dihapus=dihapus)
    for kode, _, jumlah in stat["per_status"]:
        a.status[kode] = jumlah
    return a


# --- titik masuk untuk view ----------------------------------------------------------------------------------------------------


def rekap_nasional(f, urut=URUT_JUMLAH, *, total_nasional):
    """Tabel "Pengajuan per Kanwil" untuk filter `f` (dashboard nasional).

    `total_nasional` = Angka dari statistik nasional (kartu dashboard) yang dihitung terpisah; dipakai untuk rekonsiliasi.
    Filter Wilayah/Kantor cabang dashboard ikut dihormati: hanya Kanwil yang terpilih yang memiliki angka.
    """
    per_wilayah = {}
    for (w, _), angka in _kelompok(*_basis(f, lokasi_dari_filter=True)).items():
        per_wilayah.setdefault(w, Angka()).tambah(angka)

    baris = [{"id": pk, "nama": nama, "angka": per_wilayah.get(pk, Angka())}
             for pk, nama in Wilayah.objects.pilihan().values_list("pk", "nama")]
    jumlah = Angka()
    for b in baris:
        jumlah.tambah(b["angka"])
    # Pengajuan yang tidak masuk Kanwil mana pun di daftar (seharusnya 0: Kanwil adalah foreign key wajib dan wilayah demo sudah
    # dikecualikan di kedua sisi). Dihitung dari selisih terhadap statistik nasional, bukan diasumsikan.
    tidak_terpetakan = total_nasional.total - jumlah.total
    return {
        "baris": _urutkan(baris, urut),
        "jumlah": jumlah,
        "tidak_terpetakan": tidak_terpetakan,
        "tidak_terpetakan_dihapus": total_nasional.dihapus - jumlah.dihapus,
        "cocok": tidak_terpetakan == 0 and total_nasional.dihapus == jumlah.dihapus,
        "nasional": total_nasional,
        "urut": urut,
    }


def wilayah_atau_none(wilayah_id):
    wilayah_id = id_sah(wilayah_id)
    return Wilayah.objects.pilihan().filter(pk=wilayah_id).first() if wilayah_id else None


def kantor_atau_none(wilayah, kantor_id):
    kantor_id = id_sah(kantor_id)
    return KantorCabang.objects.filter(pk=kantor_id, wilayah=wilayah).first() if kantor_id else None


def rekap_kanwil(wilayah, f, urut=URUT_JUMLAH):
    """Rincian satu Kanwil: semua Kantor Cabang-nya (termasuk yang belum punya pengajuan) + baris belum terpetakan."""
    qs4 = _batasi_wilayah(_basis(f), wilayah.pk)
    kelompok = _kelompok(*qs4)
    k, p, hk, hp = qs4
    total = ringkas(queries.statistik(k, p), hk.count() + hp.count())

    baris = [{"id": pk, "nama": nama, "angka": kelompok.get((wilayah.pk, pk), Angka())}
             for pk, nama in KantorCabang.objects.filter(wilayah=wilayah).values_list("pk", "nama")]
    jumlah_cabang = Angka()
    for b in baris:
        jumlah_cabang.tambah(b["angka"])
    belum = kelompok.get((wilayah.pk, None), Angka())
    gabungan = Angka().tambah(jumlah_cabang).tambah(belum)
    return {
        "baris": _urutkan(baris, urut),
        "jumlah_cabang": jumlah_cabang,
        "belum_terpetakan": belum,
        "gabungan": gabungan,
        "total": total,
        "cocok": gabungan.total == total.total and gabungan.dihapus == total.dihapus,
        "urut": urut,
    }


def daftar_cabang(wilayah, kantor, f, nomor_halaman):
    """Daftar pengajuan satu Kantor Cabang (kantor None = belum terpetakan) + ringkasan, pagination 50 baris server-side."""
    k, p, hk, hp = _batasi_cabang(_basis(f), wilayah.pk, kantor.pk if kantor else None)
    stat = queries.statistik(k, p)
    total = ringkas(stat, hk.count() + hp.count())
    page, baris = queries.halaman(k, p, nomor_halaman)
    return total, page, baris
