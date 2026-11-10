"""Model Aspek SDM (Tahap 4).

Lapisan data daftar dokter (raw -> kandidat -> tahap 1 -> final), sengaja dipisah:

  HasilEkstraksi (documents)  teks mentah + keluaran parser per dokumen; append-only, tidak pernah diubah
  KandidatDokter              SALINAN KERJA Verifikasi Tahap 1: satu baris per kandidat (dari OCR atau
                              ditambah manual). Nilai saran parser (nama_ocr, kategori_saran, ...) dikunci
                              setelah dibuat; nilai kerja (nama, kategori, ...) diedit admin. Tidak pernah
                              dihapus: kandidat salah ditandai DIHAPUS, duplikat ditandai DIGABUNG.
  VerifikasiDaftarDokter      SNAPSHOT append-only: TAHAP_1 (hasil Verifikasi Tahap 1) dan FINAL
                              (Verifikasi Tahap 2, disalin dari snapshot TAHAP_1 yang direview)
  DokterTerverifikasi         baris snapshot per kandidat (append-only), termasuk yang dihapus/digabung
                              agar perubahan "kandidat OCR -> tahap 1" dapat diaudit
  LogDaftarDokter             jejak audit append-only (upload, ekstraksi, ubah, hapus, gabung, tetap
                              pisah, verifikasi, kembali ke tahap 1)

Daftar dokter FINAL yang berlaku = `AspekSDM.daftar_final` (snapshot FINAL terakhir yang belum
dibuka kembali). Jumlah dokter untuk penilaian SELALU dihitung dari baris snapshot itu.

ALUR INPUT JUMLAH (credential baru, disederhanakan sesuai masukan mentor): tidak ada kandidat/verifikasi
per dokter. Admin mengunggah SATU dokumen "Rekap SIP Dokter" (nama dokter + nomor SIP; lihat
`JenisDokumen.REKAP_SIP_DOKTER`) dan mengisi JUMLAH dokter umum serta jumlah per 17 spesialis resmi
(kolom `jumlah_*` pada `AspekSDM`, tanpa batas atas). Aturan nilai sama (apps/scoring/sdm.py). Model daftar
dokter di atas TIDAK dihapus: credential lama (berisi daftar final / kandidat / dokumen daftar dokter)
tetap memakainya; lihat `AspekSDM.memakai_daftar_dokter`.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.documents.models import AppendOnlyError, Dokumen, HasilEkstraksi, JenisDokumen, _AppendOnlyModel
from apps.kredensial.models import Kredensial

from . import katalog


class JawabanSDM(models.TextChoices):
    """Jawaban butir manual. Label "Ya" ditampilkan sebagai "Ada" untuk tenaga kesehatan.

    BELUM_DIJAWAB nilai tersendiri (bukan Boolean) agar draft membedakan "belum dijawab" dari "Tidak".
    """

    BELUM_DIJAWAB = "BELUM_DIJAWAB", "Belum dijawab"
    YA = "YA", "Ada/Ya"
    TIDAK = "TIDAK", "Tidak"


class StatusDaftarDokter(models.TextChoices):
    """Status alur daftar dokter (dihitung dari AspekSDM, tidak disimpan terpisah)."""

    TAHAP_1 = "TAHAP_1", "Verifikasi Tahap 1 (draft)"
    MENUNGGU_REVIEW = "MENUNGGU_REVIEW", "Tahap 1 selesai, menunggu Review Final"
    FINAL = "FINAL", "Final"


class SumberKandidat(models.TextChoices):
    OCR = "OCR", "Hasil OCR/ekstraksi"
    MANUAL = "MANUAL", "Ditambah manual"


class StatusKandidat(models.TextChoices):
    DIPAKAI = "DIPAKAI", "Dipakai"
    DIHAPUS = "DIHAPUS", "Dihapus (bukan dokter / salah baca)"
    DIGABUNG = "DIGABUNG", "Digabung (duplikat)"


class TahapVerifikasi(models.TextChoices):
    TAHAP_1 = "TAHAP_1", "Verifikasi Tahap 1"
    FINAL = "FINAL", "Verifikasi Tahap 2 (final)"


class AksiLog(models.TextChoices):
    UPLOAD = "UPLOAD", "Upload daftar dokter"
    EKSTRAKSI = "EKSTRAKSI", "Ekstraksi/OCR"
    KELUARKAN_DOKUMEN = "KELUARKAN_DOKUMEN", "Dokumen dikeluarkan dari daftar"
    UBAH_KANDIDAT = "UBAH_KANDIDAT", "Ubah kandidat"
    TAMBAH_MANUAL = "TAMBAH_MANUAL", "Tambah dokter manual"
    HAPUS_KANDIDAT = "HAPUS_KANDIDAT", "Hapus kandidat"
    PULIHKAN_KANDIDAT = "PULIHKAN_KANDIDAT", "Pulihkan kandidat"
    GABUNG_DUPLIKAT = "GABUNG_DUPLIKAT", "Gabungkan duplikat"
    TETAP_PISAH = "TETAP_PISAH", "Duplikat: tetap pisah"
    VERIFIKASI_TAHAP_1 = "VERIFIKASI_TAHAP_1", "Konfirmasi Verifikasi Tahap 1"
    KEMBALI_TAHAP_1 = "KEMBALI_TAHAP_1", "Kembali ke Verifikasi Tahap 1"
    VERIFIKASI_FINAL = "VERIFIKASI_FINAL", "Konfirmasi daftar dokter final"


def _field_jawaban(teks):
    return models.CharField(teks, max_length=15, choices=JawabanSDM.choices, default=JawabanSDM.BELUM_DIJAWAB)


def _fk_user(teks):
    return models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name=teks, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )


LABEL_ITEM_MANUAL = dict((*katalog.TENAGA_KESEHATAN_MANUAL, *katalog.TENAGA_LAINNYA, *katalog.SERTIFIKASI))


def _field_jumlah(teks):
    """Jumlah dokter (bilangan bulat >= 0, NULL = belum diisi). Tanpa batas atas bisnis; BigInt hanya batas teknis."""
    return models.PositiveBigIntegerField(teks, null=True, blank=True)


class AspekSDM(TimeStampedModel):
    """Bagian "B. Aspek Sumber Daya Manusia": pilihan manual + jumlah dokter.

    Credential LAMA: jumlah dokter umum dan spesialis dihitung dari `daftar_final`
    (kolom `jumlah_*` kosong). Credential BARU: jumlah diinput langsung pada kolom `jumlah_*`
    (`daftar_final` kosong). Aturan nilai ada di apps/scoring/sdm.py, alur di apps/sdm/services.py.
    `nilai_aspek_a` + `rincian_nilai` adalah catatan hasil "Simpan & Lanjutkan" terakhir
    (dikosongkan lagi bila draft disimpan atau daftar dokter dibuka kembali).
    """

    ITEM = katalog.ITEM_MANUAL

    kredensial = models.OneToOneField(
        Kredensial, verbose_name="kredensial", on_delete=models.CASCADE, related_name="aspek_sdm"
    )
    apoteker = _field_jawaban(LABEL_ITEM_MANUAL["apoteker"])
    perawat = _field_jawaban(LABEL_ITEM_MANUAL["perawat"])
    perawat_rehabilitasi_medik = _field_jawaban(LABEL_ITEM_MANUAL["perawat_rehabilitasi_medik"])
    fisioterapis = _field_jawaban(LABEL_ITEM_MANUAL["fisioterapis"])
    terapis_okupasi = _field_jawaban(LABEL_ITEM_MANUAL["terapis_okupasi"])
    dokter_ruang_gawat_darurat = _field_jawaban(LABEL_ITEM_MANUAL["dokter_ruang_gawat_darurat"])
    tenaga_administrasi = _field_jawaban(LABEL_ITEM_MANUAL["tenaga_administrasi"])
    tenaga_keamanan = _field_jawaban(LABEL_ITEM_MANUAL["tenaga_keamanan"])
    tenaga_kebersihan = _field_jawaban(LABEL_ITEM_MANUAL["tenaga_kebersihan"])
    sertifikasi_hiperkes = _field_jawaban(LABEL_ITEM_MANUAL["sertifikasi_hiperkes"])
    sertifikasi_ak3 = _field_jawaban(LABEL_ITEM_MANUAL["sertifikasi_ak3"])
    sertifikasi_acls = _field_jawaban(LABEL_ITEM_MANUAL["sertifikasi_acls"])
    sertifikasi_atls = _field_jawaban(LABEL_ITEM_MANUAL["sertifikasi_atls"])
    sertifikasi_btls = _field_jawaban(LABEL_ITEM_MANUAL["sertifikasi_btls"])

    # --- Alur input jumlah (credential baru). NULL = belum diisi; 0 = tidak ada. ---
    jumlah_dokter_umum = _field_jumlah("Jumlah dokter umum")
    jumlah_penyakit_dalam = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["PENYAKIT_DALAM"])
    jumlah_bedah = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["BEDAH"])
    jumlah_mata = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["MATA"])
    jumlah_tht_kl = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["THT_KL"])
    jumlah_saraf = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["SARAF"])
    jumlah_jantung_pembuluh_darah = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["JANTUNG_PEMBULUH_DARAH"])
    jumlah_kedokteran_jiwa = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["KEDOKTERAN_JIWA"])
    jumlah_paru = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["PARU"])
    jumlah_orthopedi_traumatologi = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["ORTHOPEDI_TRAUMATOLOGI"])
    jumlah_urologi = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["UROLOGI"])
    jumlah_bedah_saraf = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["BEDAH_SARAF"])
    jumlah_bedah_thorax_kardiak_vaskuler = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["BEDAH_THORAX_KARDIAK_VASKULER"])
    jumlah_bedah_mulut = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["BEDAH_MULUT"])
    jumlah_anastesi = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["ANASTESI"])
    jumlah_kedokteran_fisik_rehabilitasi = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["KEDOKTERAN_FISIK_REHABILITASI"])
    jumlah_radiologi = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["RADIOLOGI"])
    jumlah_gizi_klinik = _field_jumlah(katalog.LABEL_SPESIALISASI_RESMI["GIZI_KLINIK"])

    verifikasi_tahap_1 = models.ForeignKey(
        "VerifikasiDaftarDokter",
        verbose_name="snapshot Verifikasi Tahap 1 yang menunggu review",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    daftar_final = models.ForeignKey(
        "VerifikasiDaftarDokter",
        verbose_name="daftar dokter final yang berlaku",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )

    nilai_aspek_a = models.PositiveSmallIntegerField("Nilai Aspek (a) tercatat", null=True, blank=True)
    rincian_nilai = models.JSONField("rincian nilai tercatat", default=dict, blank=True)
    daftar_final_dinilai = models.ForeignKey(
        "VerifikasiDaftarDokter",
        verbose_name="daftar final yang dipakai saat dinilai",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    dinilai_pada = models.DateTimeField("dinilai pada", null=True, blank=True)
    dinilai_oleh = _fk_user("dinilai oleh")
    diperbarui_oleh = _fk_user("terakhir diperbarui oleh")
    # Rekap SIP Dokter (baris DokterRekapSIP) yang sudah diperiksa admin; dikosongkan lagi bila baris berubah.
    rekap_dikonfirmasi_pada = models.DateTimeField("rekap SIP dikonfirmasi pada", null=True, blank=True)
    rekap_dikonfirmasi_oleh = _fk_user("rekap SIP dikonfirmasi oleh")

    class Meta:
        verbose_name = "aspek SDM"
        verbose_name_plural = "aspek SDM"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(**{f"{nama}__in": JawabanSDM.values}), name=f"aspeksdm_{nama}_valid"
            )
            for nama in katalog.ITEM_MANUAL
        ]

    def __str__(self):
        return f"Aspek SDM - {self.kredensial}"

    @classmethod
    def label_item(cls, nama):
        return LABEL_ITEM_MANUAL[nama]

    def jawaban(self):
        return {nama: getattr(self, nama) for nama in self.ITEM}

    def jumlah(self):
        """{nama field jumlah: int | None} untuk alur input jumlah (None = belum diisi)."""
        return {nama: getattr(self, nama) for nama in katalog.FIELD_JUMLAH}

    @property
    def punya_input_jumlah(self):
        """True bila alur input jumlah sudah dipakai (ada jumlah terisi atau Rekap SIP Dokter)."""
        if any(v is not None for v in self.jumlah().values()):
            return True
        if self.pk is None or not self.kredensial_id:
            return False
        return Dokumen.objects.filter(kredensial_id=self.kredensial_id, jenis=JenisDokumen.REKAP_SIP_DOKTER).exists()

    @property
    def memakai_daftar_dokter(self):
        """True bila credential ini memakai alur LAMA (daftar dokter + Verifikasi Tahap 1/2).

        Ditentukan dari data yang sudah ada, bukan kolom penanda, sehingga credential lama tidak perlu
        diklasifikasi ulang: ada jumlah terisi -> alur baru; ada daftar final atau snapshot Tahap 1 -> alur
        lama; ada Rekap SIP Dokter -> alur baru; ada kandidat atau dokumen daftar dokter -> alur lama; selain
        itu (credential baru / draft kosong) -> alur baru.
        """
        if any(v is not None for v in self.jumlah().values()):
            return False
        if self.daftar_final_id or self.verifikasi_tahap_1_id:
            return True
        if self.pk is None or not self.kredensial_id:
            return False
        if Dokumen.objects.filter(kredensial_id=self.kredensial_id, jenis=JenisDokumen.REKAP_SIP_DOKTER).exists():
            return False
        return (
            KandidatDokter.objects.filter(kredensial_id=self.kredensial_id).exists()
            or Dokumen.objects.filter(kredensial_id=self.kredensial_id, jenis=JenisDokumen.DAFTAR_DOKTER_AKTIF).exists()
        )

    def belum_dijawab(self):
        return [nama for nama, nilai in self.jawaban().items() if nilai == JawabanSDM.BELUM_DIJAWAB]

    @property
    def status_daftar_dokter(self):
        if self.daftar_final_id:
            return StatusDaftarDokter.FINAL
        if self.verifikasi_tahap_1_id:
            return StatusDaftarDokter.MENUNGGU_REVIEW
        return StatusDaftarDokter.TAHAP_1


# Field saran parser pada KandidatDokter: diisi sekali saat kandidat dibuat, tidak pernah diubah.
FIELD_SARAN = (
    "kredensial_id",
    "dokumen_id",
    "hasil_ekstraksi_id",
    "nomor_baris",
    "teks_baris",
    "sumber",
    "nama_ocr",
    "kategori_saran",
    "spesialisasi_saran",
    "spesialisasi_lainnya_saran",
    "status_aktif_saran",
    "gelar_terdeteksi",
    "catatan_parser",
    "confidence",
)
# Field kerja Verifikasi Tahap 1 yang dapat diedit admin.
FIELD_KERJA = ("nama", "kategori", "spesialisasi", "spesialisasi_lainnya", "status_aktif")


def _kategori_field(teks, **kwargs):
    return models.CharField(teks, max_length=30, choices=katalog.KATEGORI_DOKTER, **kwargs)


def _spesialisasi_field(teks):
    return models.CharField(teks, max_length=40, choices=katalog.SPESIALISASI, blank=True, default="")


def _constraint_klasifikasi(prefix, kategori="kategori", spesialisasi="spesialisasi", lainnya="spesialisasi_lainnya"):
    """Spesialisasi hanya untuk dokter spesialis; teks "lainnya" hanya untuk spesialisasi LAINNYA."""
    return [
        models.CheckConstraint(
            condition=models.Q(**{f"{kategori}__in": [k for k, _ in katalog.KATEGORI_DOKTER]}),
            name=f"{prefix}_kategori_valid",
        ),
        models.CheckConstraint(
            condition=models.Q(**{f"{spesialisasi}__in": ["", *(k for k, _ in katalog.SPESIALISASI)]}),
            name=f"{prefix}_spesialisasi_valid",
        ),
        models.CheckConstraint(
            condition=models.Q(**{kategori: katalog.DOKTER_SPESIALIS}) | models.Q(**{spesialisasi: ""}),
            name=f"{prefix}_spesialisasi_hanya_spesialis",
        ),
        models.CheckConstraint(
            condition=models.Q(**{spesialisasi: katalog.SPESIALISASI_LAINNYA}) | models.Q(**{lainnya: ""}),
            name=f"{prefix}_lainnya_hanya_lainnya",
        ),
    ]


class KandidatDokter(TimeStampedModel):
    """Salinan kerja Verifikasi Tahap 1 (lihat docstring modul).

    Hanya diubah lewat apps/sdm/services.py dan hanya selama daftar dokter belum
    dikonfirmasi Tahap 1. Field saran parser (`FIELD_SARAN`) ditolak bila diubah.
    `dokumen_sip` disiapkan untuk menautkan dokter ke SIP (Aspek Legalitas) pada tahap
    berikutnya; tidak pernah diisi otomatis berdasarkan kemiripan nama.
    """

    kredensial = models.ForeignKey(
        Kredensial, verbose_name="kredensial", on_delete=models.PROTECT, related_name="kandidat_dokter"
    )
    dokumen = models.ForeignKey(
        Dokumen,
        verbose_name="dokumen sumber",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="kandidat_dokter",
        limit_choices_to={"jenis": JenisDokumen.DAFTAR_DOKTER_AKTIF},
    )
    hasil_ekstraksi = models.ForeignKey(
        HasilEkstraksi, verbose_name="hasil ekstraksi sumber", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    nomor_baris = models.PositiveIntegerField("nomor baris pada teks mentah", null=True, blank=True)
    teks_baris = models.TextField("teks baris sumber", blank=True, editable=False)
    sumber = models.CharField("sumber", max_length=10, choices=SumberKandidat.choices)

    nama_ocr = models.CharField("nama hasil OCR", max_length=200, blank=True, editable=False)
    kategori_saran = _kategori_field("kategori saran parser", blank=True, default="", editable=False)
    spesialisasi_saran = models.CharField(
        "spesialisasi saran parser", max_length=40, choices=katalog.SPESIALISASI, blank=True, default="", editable=False
    )
    spesialisasi_lainnya_saran = models.CharField(
        "spesialisasi lain saran parser", max_length=100, blank=True, default="", editable=False
    )
    status_aktif_saran = models.BooleanField("status aktif saran parser", null=True, blank=True, editable=False)
    gelar_terdeteksi = models.JSONField("gelar terdeteksi", default=list, blank=True, editable=False)
    catatan_parser = models.JSONField("catatan parser", default=list, blank=True, editable=False)
    confidence = models.FloatField("confidence OCR dokumen (0-100)", null=True, blank=True, editable=False)

    nama = models.CharField("nama dokter", max_length=200)
    kategori = _kategori_field("kategori", default=katalog.BELUM_TERKLASIFIKASI)
    spesialisasi = _spesialisasi_field("spesialisasi")
    spesialisasi_lainnya = models.CharField("spesialisasi lain (sebutkan)", max_length=100, blank=True, default="")
    status_aktif = models.BooleanField("aktif", default=True)
    status = models.CharField("status kandidat", max_length=10, choices=StatusKandidat.choices, default=StatusKandidat.DIPAKAI)
    digabung_ke = models.ForeignKey(
        "self", verbose_name="digabung ke", on_delete=models.PROTECT, null=True, blank=True, related_name="duplikat_digabung"
    )
    dokumen_sip = models.ForeignKey(
        Dokumen,
        verbose_name="SIP terkait (dikonfirmasi admin)",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        limit_choices_to={"jenis": JenisDokumen.SIP},
    )
    diedit_manual = models.BooleanField("diedit manual", default=False)
    field_diubah = models.JSONField("field yang diubah dari saran OCR", default=list, blank=True)
    dibuat_oleh = _fk_user("dibuat oleh")
    diubah_oleh = _fk_user("terakhir diubah oleh")

    class Meta:
        ordering = ["pk"]
        verbose_name = "kandidat dokter"
        verbose_name_plural = "kandidat dokter"
        indexes = [models.Index(fields=["kredensial", "status"], name="kandidat_kred_status")]
        constraints = [
            *_constraint_klasifikasi("kandidat"),
            models.CheckConstraint(condition=models.Q(sumber__in=SumberKandidat.values), name="kandidat_sumber_valid"),
            models.CheckConstraint(condition=models.Q(status__in=StatusKandidat.values), name="kandidat_status_valid"),
            models.CheckConstraint(
                condition=(models.Q(status=StatusKandidat.DIGABUNG) & models.Q(digabung_ke__isnull=False))
                | (~models.Q(status=StatusKandidat.DIGABUNG) & models.Q(digabung_ke__isnull=True)),
                name="kandidat_digabung_ke_konsisten",
            ),
            models.CheckConstraint(
                condition=models.Q(digabung_ke__isnull=True) | ~models.Q(digabung_ke=models.F("id")),
                name="kandidat_tidak_digabung_ke_diri",
            ),
        ]

    def __str__(self):
        return f"{self.nama} ({self.get_kategori_display()})"

    @classmethod
    def from_db(cls, db, field_names, values):
        obj = super().from_db(db, field_names, values)
        obj._saran_asli = {nama: getattr(obj, nama) for nama in FIELD_SARAN if nama in obj.__dict__}
        return obj

    def save(self, *args, **kwargs):
        asli = getattr(self, "_saran_asli", None)
        if not self._state.adding and asli is not None:
            berubah = [nama for nama, nilai in asli.items() if getattr(self, nama) != nilai]
            if berubah:
                raise AppendOnlyError(
                    f"Nilai saran OCR/sumber kandidat tidak boleh diubah ({', '.join(berubah)}); "
                    "yang diedit admin adalah nilai kerja (nama, kategori, spesialisasi, status aktif)."
                )
        super().save(*args, **kwargs)
        self._saran_asli = {nama: getattr(self, nama) for nama in FIELD_SARAN}

    @property
    def dipakai(self):
        return self.status == StatusKandidat.DIPAKAI

    @property
    def label_spesialisasi(self):
        if self.spesialisasi == katalog.SPESIALISASI_LAINNYA:
            return self.spesialisasi_lainnya or "Spesialisasi lain"
        return katalog.LABEL_SPESIALISASI_RESMI.get(self.spesialisasi, "")

    @property
    def label_spesialisasi_saran(self):
        if self.spesialisasi_saran == katalog.SPESIALISASI_LAINNYA:
            return self.spesialisasi_lainnya_saran or "Spesialisasi lain"
        return katalog.LABEL_SPESIALISASI_RESMI.get(self.spesialisasi_saran, "")


class SumberRekap(models.TextChoices):
    SIP = "SIP", "Dibaca dari SIP"
    EXCEL = "EXCEL", "Dari file Excel"
    MANUAL = "MANUAL", "Ditambah manual"


class DokterRekapSIP(TimeStampedModel):
    """Satu baris Rekap SIP Dokter (alur input jumlah): nama, jenis dokter, nomor SIP, masa berlaku.

    Dibuat dari SIP yang diupload pada Aspek Legalitas (satu SIP per halaman, dibaca otomatis), dari file Excel rekap,
    atau ditambah manual; seluruh isian dapat dikoreksi admin. Teks hasil baca asli tetap di HasilEkstraksi
    (append-only). Setelah dikonfirmasi (`AspekSDM.rekap_dikonfirmasi_pada`), jumlah per jenis mengisi jumlah dokter
    Aspek SDM. Data ini juga menjadi dasar master dokter per faskes (nama, nomor SIP, masa berlaku).
    """

    kredensial = models.ForeignKey(
        Kredensial, verbose_name="kredensial", on_delete=models.CASCADE, related_name="rekap_sip"
    )
    dokumen = models.ForeignKey(
        Dokumen,
        verbose_name="dokumen sumber",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="baris_rekap_sip",
    )
    halaman = models.PositiveIntegerField("halaman pada dokumen sumber", null=True, blank=True)
    sumber = models.CharField("sumber", max_length=10, choices=SumberRekap.choices)
    nama = models.CharField("nama dokter", max_length=200, blank=True)
    nomor_sip = models.CharField("nomor SIP", max_length=150, blank=True)
    berlaku_sampai = models.DateField("berlaku sampai", null=True, blank=True)
    kategori = _kategori_field("jenis dokter", default=katalog.BELUM_TERKLASIFIKASI)
    spesialisasi = _spesialisasi_field("spesialisasi")
    spesialisasi_lainnya = models.CharField("spesialisasi lain (sebutkan)", max_length=100, blank=True, default="")
    catatan = models.JSONField("catatan hasil baca", default=list, blank=True)
    diubah_oleh = _fk_user("terakhir diubah oleh")

    class Meta:
        ordering = ["pk"]
        verbose_name = "baris rekap SIP dokter"
        verbose_name_plural = "rekap SIP dokter"
        indexes = [models.Index(fields=["kredensial", "dokumen"], name="rekapsip_kred_dok")]
        constraints = [
            *_constraint_klasifikasi("rekapsip"),
            models.CheckConstraint(condition=models.Q(sumber__in=SumberRekap.values), name="rekapsip_sumber_valid"),
        ]

    def __str__(self):
        return f"{self.nama or '(tanpa nama)'} - {self.nomor_sip or '-'}"

    @property
    def label_jenis(self):
        if self.kategori != katalog.DOKTER_SPESIALIS:
            return dict(katalog.KATEGORI_DOKTER).get(self.kategori, "")
        if self.spesialisasi == katalog.SPESIALISASI_LAINNYA:
            return f"Spesialis {self.spesialisasi_lainnya or 'lain'}"
        label = katalog.LABEL_SPESIALISASI_RESMI.get(self.spesialisasi, "")
        # Huruf pertama saja yang dikecilkan: singkatan tetap kapital ("... (THT-KL)", bukan "(tht-kl)").
        return f"Spesialis {label[:1].lower()}{label[1:]}".strip()


class VerifikasiDaftarDokter(_AppendOnlyModel):
    """Snapshot hasil verifikasi daftar dokter (append-only).

    TAHAP_1: dibuat saat admin menekan "Konfirmasi Verifikasi Tahap 1" (salinan semua kandidat).
    FINAL  : dibuat saat admin menekan "KONFIRMASI DAFTAR DOKTER FINAL"; baris disalin dari
             snapshot TAHAP_1 yang direview (`berdasarkan`), sehingga yang difinalkan tepat
             sama dengan yang ditampilkan di Review Final.
    `ringkasan` = jumlah per kategori/spesialisasi saat snapshot dibuat (audit); penilaian
    tetap menghitung ulang dari baris `dokter`.
    """

    kredensial = models.ForeignKey(
        Kredensial, verbose_name="kredensial", on_delete=models.PROTECT, related_name="verifikasi_daftar_dokter"
    )
    tahap = models.CharField("tahap", max_length=10, choices=TahapVerifikasi.choices)
    berdasarkan = models.ForeignKey(
        "self", verbose_name="berdasarkan snapshot tahap 1", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    dokumen_sumber = models.JSONField("dokumen sumber (id, nama file, SHA-256)", default=list, blank=True)
    ringkasan = models.JSONField("ringkasan jumlah", default=dict, blank=True)
    diverifikasi_oleh = _fk_user("diverifikasi oleh")
    diverifikasi_pada = models.DateTimeField("diverifikasi pada", default=timezone.now)

    class Meta:
        ordering = ["-pk"]
        verbose_name = "verifikasi daftar dokter"
        verbose_name_plural = "verifikasi daftar dokter"
        constraints = [
            models.CheckConstraint(condition=models.Q(tahap__in=TahapVerifikasi.values), name="verifdokter_tahap_valid"),
            models.CheckConstraint(
                condition=~models.Q(tahap=TahapVerifikasi.FINAL) | models.Q(berdasarkan__isnull=False),
                name="verifdokter_final_berdasarkan_tahap1",
            ),
        ]

    def __str__(self):
        return f"{self.get_tahap_display()} #{self.pk} - {self.kredensial}"


class DokterTerverifikasi(_AppendOnlyModel):
    """Satu baris dokter pada snapshot verifikasi (append-only).

    Menyimpan nilai saran OCR dan nilai hasil verifikasi berdampingan (audit perubahan).
    Baris yang dihitung sebagai dokter aktif: `status_kandidat == DIPAKAI` dan `status_aktif`.
    """

    verifikasi = models.ForeignKey(
        VerifikasiDaftarDokter, verbose_name="verifikasi", on_delete=models.CASCADE, related_name="dokter"
    )
    kandidat = models.ForeignKey(KandidatDokter, verbose_name="kandidat", on_delete=models.PROTECT, related_name="+")
    dokumen = models.ForeignKey(Dokumen, verbose_name="dokumen sumber", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    hasil_ekstraksi = models.ForeignKey(
        HasilEkstraksi, verbose_name="hasil ekstraksi sumber", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    nomor_baris = models.PositiveIntegerField("nomor baris", null=True, blank=True)
    sumber = models.CharField("sumber", max_length=10, choices=SumberKandidat.choices)
    nama_ocr = models.CharField("nama hasil OCR", max_length=200, blank=True)
    kategori_saran = _kategori_field("kategori saran parser", blank=True, default="")
    spesialisasi_saran = models.CharField(
        "spesialisasi saran parser", max_length=40, choices=katalog.SPESIALISASI, blank=True, default=""
    )
    nama = models.CharField("nama dokter", max_length=200)
    kategori = _kategori_field("kategori")
    spesialisasi = _spesialisasi_field("spesialisasi")
    spesialisasi_lainnya = models.CharField("spesialisasi lain", max_length=100, blank=True, default="")
    status_aktif = models.BooleanField("aktif")
    confidence = models.FloatField("confidence OCR dokumen", null=True, blank=True)
    status_kandidat = models.CharField("status kandidat", max_length=10, choices=StatusKandidat.choices)
    digabung_ke = models.ForeignKey(
        KandidatDokter, verbose_name="digabung ke", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    diedit_manual = models.BooleanField("diedit manual")
    field_diubah = models.JSONField("field yang diubah dari saran OCR", default=list, blank=True)
    dokumen_sip = models.ForeignKey(
        Dokumen, verbose_name="SIP terkait", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["pk"]
        verbose_name = "dokter terverifikasi"
        verbose_name_plural = "dokter terverifikasi"
        constraints = [
            *_constraint_klasifikasi("dokterverif"),
            models.CheckConstraint(
                condition=models.Q(status_kandidat__in=StatusKandidat.values), name="dokterverif_status_valid"
            ),
            models.UniqueConstraint(fields=["verifikasi", "kandidat"], name="dokterverif_kandidat_unik"),
        ]

    def __str__(self):
        return f"{self.nama} ({self.get_kategori_display()})"

    @property
    def dihitung(self):
        """True bila dihitung sebagai dokter aktif pada daftar (bukan dihapus/digabung, status aktif)."""
        return self.status_kandidat == StatusKandidat.DIPAKAI and self.status_aktif

    @property
    def label_spesialisasi(self):
        if self.spesialisasi == katalog.SPESIALISASI_LAINNYA:
            return self.spesialisasi_lainnya or "Spesialisasi lain"
        return katalog.LABEL_SPESIALISASI_RESMI.get(self.spesialisasi, "")


class LogDaftarDokter(_AppendOnlyModel):
    """Jejak audit alur daftar dokter (append-only). `data` hanya berisi nilai field yang relevan."""

    kredensial = models.ForeignKey(
        Kredensial, verbose_name="kredensial", on_delete=models.PROTECT, related_name="log_daftar_dokter"
    )
    aksi = models.CharField("aksi", max_length=30, choices=AksiLog.choices)
    kandidat = models.ForeignKey(
        KandidatDokter, verbose_name="kandidat", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    kandidat_lain = models.ForeignKey(
        KandidatDokter,
        verbose_name="kandidat pasangan (duplikat)",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    dokumen = models.ForeignKey(Dokumen, verbose_name="dokumen", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    verifikasi = models.ForeignKey(
        VerifikasiDaftarDokter, verbose_name="verifikasi", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    data = models.JSONField("data", default=dict, blank=True)
    oleh = _fk_user("oleh")
    pada = models.DateTimeField("pada", default=timezone.now)

    class Meta:
        ordering = ["-pk"]
        verbose_name = "log daftar dokter"
        verbose_name_plural = "log daftar dokter"
        indexes = [models.Index(fields=["kredensial", "aksi"], name="logdokter_kred_aksi")]
        constraints = [
            models.CheckConstraint(condition=models.Q(aksi__in=AksiLog.values), name="logdokter_aksi_valid"),
        ]

    def __str__(self):
        return f"{self.get_aksi_display()} - {self.kredensial} ({self.pada:%Y-%m-%d %H:%M})"
