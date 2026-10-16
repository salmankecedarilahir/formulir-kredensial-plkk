"""Aturan nilai Aspek SDM (fungsi murni: tanpa request, template, maupun database).

Hanya subtotal internal bagian SDM = "Nilai Aspek (a)". Pembobotan (a x 4), total
nilai akhir, persentase (/319), dan kategori kredensial BUKAN bagian modul ini.

Aturan jumlah dokter umum (formulir resmi):

    1-5          -> nilai 1
    lebih dari 6 -> nilai 2
    tepat 6      -> BELUM ADA ATURAN: status PERLU KONFIRMASI, tanpa nilai
    0            -> BELUM ADA ATURAN (docs/ARSITEKTUR.md bagian 9): PERLU KONFIRMASI, tanpa nilai

Nilai "a" hanya FINAL bila setiap butir FINAL. Satu butir PERLU KONFIRMASI atau
BELUM LENGKAP membuat nilai a tidak dapat difinalisasi (subtotal sementara tetap
dapat ditampilkan sebagai informasi, tidak pernah sebagai nilai final).
"""

from dataclasses import dataclass, field

STATUS_FINAL = "FINAL"
STATUS_PERLU_KONFIRMASI = "NEEDS_REVIEW"
STATUS_BELUM_LENGKAP = "BELUM_LENGKAP"

LABEL_STATUS = {
    STATUS_FINAL: "Final",
    STATUS_PERLU_KONFIRMASI: "PERLU KONFIRMASI",
    STATUS_BELUM_LENGKAP: "Belum lengkap",
}

PESAN_DOKTER_UMUM_6 = "Perlu konfirmasi aturan jumlah dokter umum tepat 6"
PESAN_DOKTER_UMUM_0 = "Perlu konfirmasi aturan jumlah dokter umum 0 (belum ada aturan penilaian)"
PESAN_JUMLAH_BELUM_ADA = "Jumlah dokter belum tersedia."
PESAN_ATURAN_6_BELUM_DIKONFIRMASI = "Aturan penilaian untuk jumlah dokter umum tepat 6 belum dikonfirmasi."
PESAN_ATURAN_0_BELUM_DIKONFIRMASI = "Aturan penilaian untuk jumlah dokter umum 0 belum dikonfirmasi."

JAWABAN_YA = "YA"
JAWABAN_TIDAK = "TIDAK"


@dataclass(frozen=True)
class NilaiButir:
    kode: str
    label: str
    nilai: int | None
    status: str
    keterangan: str = ""

    @property
    def final(self):
        return self.status == STATUS_FINAL


@dataclass(frozen=True)
class HasilNilaiSDM:
    butir: tuple
    status: str
    nilai_aspek: int | None  # hanya terisi bila status FINAL
    subtotal_sementara: int  # jumlah nilai butir yang sudah final; INFORMASI, bukan nilai final
    pesan: tuple = field(default_factory=tuple)

    @property
    def final(self):
        return self.status == STATUS_FINAL


def nilai_jumlah_dokter_umum(jumlah):
    """Nilai butir "Jumlah dokter umum". Kembalikan (nilai, status, keterangan).

    `jumlah` None = jumlah dokter belum tersedia (belum diisi / daftar belum final): belum lengkap.
    Tidak ada batas atas jumlah: angka berapa pun di atas 6 bernilai 2. Tepat 6 dan 0 tidak
    pernah diberi nilai sampai aturannya dikonfirmasi.
    """
    if jumlah is None:
        return None, STATUS_BELUM_LENGKAP, PESAN_JUMLAH_BELUM_ADA
    if jumlah < 0:
        raise ValueError("Jumlah dokter umum tidak boleh negatif.")
    if jumlah == 6:
        return None, STATUS_PERLU_KONFIRMASI, PESAN_DOKTER_UMUM_6
    if jumlah == 0:
        return None, STATUS_PERLU_KONFIRMASI, PESAN_DOKTER_UMUM_0
    if 1 <= jumlah <= 5:
        return 1, STATUS_FINAL, "1-5 dokter umum"
    return 2, STATUS_FINAL, "lebih dari 6 dokter umum"  # jumlah > 6


def nilai_ada(jumlah):
    """Dokter spesialis per kategori resmi: jumlah > 0 -> Ada (1); 0 -> Tidak (0)."""
    if jumlah is None:
        return None, STATUS_BELUM_LENGKAP, PESAN_JUMLAH_BELUM_ADA
    if jumlah < 0:
        raise ValueError("Jumlah dokter tidak boleh negatif.")
    return (1, STATUS_FINAL, "Ada") if jumlah > 0 else (0, STATUS_FINAL, "Tidak")


def nilai_jawaban_manual(jawaban, label_ya="Ya"):
    """Pilihan manual admin: YA/ADA -> 1, TIDAK -> 0, lainnya (belum dijawab) -> belum lengkap."""
    if jawaban == JAWABAN_YA:
        return 1, STATUS_FINAL, label_ya
    if jawaban == JAWABAN_TIDAK:
        return 0, STATUS_FINAL, "Tidak"
    return None, STATUS_BELUM_LENGKAP, "Belum dijawab"


def hitung_nilai_aspek_sdm(*, jumlah_dokter_umum, jumlah_per_spesialisasi, spesialisasi_resmi, jawaban_manual):
    """Hitung Nilai Aspek SDM (a) dari butir-butirnya.

    - jumlah_dokter_umum: int, atau None bila jumlah dokter belum tersedia
    - jumlah_per_spesialisasi: {kode: int | None} untuk kategori resmi (None = belum diisi), atau None bila belum tersedia
    - spesialisasi_resmi: urutan ((kode, label), ...) 17 kategori resmi; spesialisasi lain diabaikan
    - jawaban_manual: urutan ((kode, label, jawaban, label_ya), ...)
    """
    butir = []
    nilai, status, ket = nilai_jumlah_dokter_umum(jumlah_dokter_umum)
    butir.append(NilaiButir("jumlah_dokter_umum", "Jumlah dokter umum", nilai, status, ket))
    for kode, label in spesialisasi_resmi:
        jumlah = None if jumlah_per_spesialisasi is None else jumlah_per_spesialisasi.get(kode, 0)
        nilai, status, ket = nilai_ada(jumlah)
        butir.append(NilaiButir(f"spesialis_{kode}", label, nilai, status, ket))
    for kode, label, jawaban, label_ya in jawaban_manual:
        nilai, status, ket = nilai_jawaban_manual(jawaban, label_ya)
        butir.append(NilaiButir(kode, label, nilai, status, ket))

    subtotal = sum(b.nilai for b in butir if b.final)
    perlu_konfirmasi = [b for b in butir if b.status == STATUS_PERLU_KONFIRMASI]
    belum = [b for b in butir if b.status == STATUS_BELUM_LENGKAP]
    pesan = [b.keterangan for b in perlu_konfirmasi]
    if perlu_konfirmasi:
        status_akhir = STATUS_PERLU_KONFIRMASI
    elif belum:
        status_akhir = STATUS_BELUM_LENGKAP
    else:
        status_akhir = STATUS_FINAL
    if belum:
        pesan.append(f"{len(belum)} butir belum lengkap.")
    return HasilNilaiSDM(
        butir=tuple(butir),
        status=status_akhir,
        nilai_aspek=subtotal if status_akhir == STATUS_FINAL else None,
        subtotal_sementara=subtotal,
        pesan=tuple(pesan),
    )
