from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.faskes.faskes_baru import LABEL_JENIS as LABEL_JENIS_FASKES_BARU
from apps.faskes.klasifikasi import alasan_tidak_bisa_dibuat
from apps.faskes.models import AWALAN_KODE_FASKES_BARU, Faskes

PERIODE_MIN = 2000
PERIODE_MAX = 2100
PERIODE_KREDENSIAL_BARU = 2027


class StatusKredensial(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    IN_PROGRESS = "IN_PROGRESS", "Sedang diisi"
    READY_FOR_EXPORT = "READY_FOR_EXPORT", "Siap export PDF"
    WAITING_SIGNED_DOCUMENT = "WAITING_SIGNED_DOCUMENT", "Menunggu PDF bertanda tangan"
    COMPLETED = "COMPLETED", "Selesai"


class JenisRumahSakit(models.TextChoices):
    """Pilihan "Jenis" pada formulir resmi (hanya dua)."""

    RUMAH_SAKIT_UMUM = "RUMAH_SAKIT_UMUM", "Rumah sakit umum"
    RUMAH_SAKIT_KHUSUS = "RUMAH_SAKIT_KHUSUS", "Rumah sakit khusus"


class StatusKepemilikan(models.TextChoices):
    """Pilihan "Status Kepemilikan" pada formulir resmi (hanya tiga)."""

    PEMERINTAH_PUSAT = "PEMERINTAH_PUSAT", "Pemerintah pusat"
    PEMERINTAH_DAERAH = "PEMERINTAH_DAERAH", "Pemerintah daerah"
    SWASTA = "SWASTA", "Swasta"


def validasi_mengandung_angka(nilai):
    """Validasi paling longgar untuk nomor/kode: bila diisi, harus ada minimal satu angka.

    Format resmi (mis. NPWP, nomor telepon) belum ditentukan, sehingga nilai
    tidak dinormalisasi dan formatnya tidak dibatasi.
    """
    if nilai and not any(ch.isdecimal() for ch in nilai):
        raise ValidationError("Harus mengandung angka.", code="tanpa_angka")


class Kredensial(TimeStampedModel):
    """Satu pengajuan kredensial untuk satu faskes pada satu periode (tahun).

    Satu faskes boleh memiliki banyak kredensial (histori), termasuk beberapa pengajuan pada periode yang sama.
    `versi` = nomor urut pengajuan untuk faskes + periode (1, 2, 3, ...; ditetapkan services.nomor_pengajuan_berikutnya,
    sama dengan arti nomor yang diberikan migrasi 0002 kepada kredensial ganda lama). Kombinasi faskes + periode + versi
    unik. Setiap pengajuan berdiri sendiri: pengajuan baru adalah draft kosong (bukan salinan/revisi pengajuan lain) dan
    tidak mengubah pengajuan lain. Identitas unik pengajuan = pk.

    Kredensial adalah dokumen historis, karena itu nama, kode, dan wilayah faskes
    disalin (snapshot) saat dibuat dan tidak berubah walau master Faskes
    diubah. `faskes` tetap menjadi referensi ke master. Data formulir (identitas,
    aspek-aspek, dokumen, nilai) disimpan pada model terpisah yang mengacu ke
    Kredensial ini.
    """

    # Status yang masih mengizinkan identitas dan isian formulir diubah. WAITING_SIGNED_DOCUMENT dan COMPLETED
    # (dokumen akhir sudah dibuat / PDF bertanda tangan sudah diupload) TETAP boleh diedit: revisi data lalu export
    # ulang membuat versi baru tanpa mengubah riwayat export maupun PDF bertanda tangan (apps/export_pdf).
    # READY_FOR_EXPORT belum dipakai oleh alur mana pun dan tetap terkunci.
    STATUS_IDENTITAS_BISA_DIEDIT = frozenset(
        {
            StatusKredensial.DRAFT,
            StatusKredensial.IN_PROGRESS,
            StatusKredensial.WAITING_SIGNED_DOCUMENT,
            StatusKredensial.COMPLETED,
        }
    )

    faskes = models.ForeignKey(
        Faskes,
        verbose_name="faskes",
        # Faskes yang sudah memiliki histori kredensial tidak boleh terhapus.
        on_delete=models.PROTECT,
        related_name="kredensial",
    )
    # Snapshot master faskes saat kredensial dibuat; diisi otomatis oleh save().
    nama_faskes_snapshot = models.CharField("nama faskes (snapshot)", max_length=255, editable=False)
    kode_faskes_snapshot = models.CharField("kode faskes (snapshot)", max_length=30, editable=False)
    wilayah_snapshot = models.CharField("wilayah (snapshot)", max_length=100, editable=False)

    # Existing credentials remain RS; no inference/backfill from the current master classification.
    jenis_formulir = models.CharField(max_length=10, choices=[("RS", "Rumah Sakit"), ("PRATAMA", "Pratama")],
                                     default="RS", db_default="RS", editable=False)
    jenis_faskes_snapshot = models.CharField(max_length=30, blank=True, default="", db_default="", editable=False)
    # Dasar keputusan formulir saat draft dibuat (apps.faskes.klasifikasi.DASAR_*). "" = histori / alur lama.
    # NAMA dan DEFAULT_RS adalah routing dari nama faskes, BUKAN klasifikasi resmi. FASKES_BARU = faskes tidak ada di
    # daftar master: jenis (jenis_faskes_snapshot) dan formulir dipilih pengguna (apps.faskes.faskes_baru).
    dasar_formulir = models.CharField(
        max_length=20, blank=True, default="", db_default="", editable=False,
        choices=[("", "Alur lama"), ("TERVERIFIKASI", "Klasifikasi terverifikasi"), ("NAMA", "Penanda pada nama"),
                 ("DEFAULT_RS", "Default routing RS"), ("FASKES_BARU", "Faskes baru (pilihan pengguna)")],
    )

    periode = models.PositiveSmallIntegerField(
        "periode (tahun)",
        validators=[MinValueValidator(PERIODE_MIN), MaxValueValidator(PERIODE_MAX)],
    )
    versi = models.PositiveSmallIntegerField("versi", default=1, validators=[MinValueValidator(1)])
    status = models.CharField(
        "status",
        max_length=30,
        choices=StatusKredensial.choices,
        default=StatusKredensial.DRAFT,
        db_index=True,
    )
    dibuat_oleh = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="dibuat oleh",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    # SHA-256 identitas browser pembuat (mode demo tanpa login, apps.kredensial.pemilik). Kosong = kredensial lama/dibuat
    # di luar mode itu: tidak dimiliki browser mana pun sehingga tidak dapat dibuka saat KREDENSIAL_PER_BROWSER_AKTIF hidup.
    pemilik_browser = models.CharField("pemilik (browser)", max_length=64, null=True, blank=True, editable=False, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "kredensial"
        verbose_name_plural = "kredensial"
        constraints = [
            models.CheckConstraint(condition=models.Q(jenis_formulir__in=["RS", "PRATAMA"]),
                                   name="kredensial_formulir_valid"),
            models.CheckConstraint(condition=models.Q(dasar_formulir__in=["", "TERVERIFIKASI", "NAMA", "DEFAULT_RS",
                                                                           "FASKES_BARU"]),
                                   name="kredensial_dasar_valid"),
            models.CheckConstraint(condition=~models.Q(dasar_formulir="DEFAULT_RS") | models.Q(jenis_formulir="RS"),
                                   name="kredensial_default_rs_hanya_rs"),
            # Pratama: jenis Pratama; atau faskes baru berjenis Rumah Sakit yang dikonfirmasi memakai Formulir Pratama.
            models.CheckConstraint(condition=models.Q(jenis_formulir="RS") | models.Q(
                jenis_faskes_snapshot__in=["KLINIK", "PUSKESMAS", "BALAI_PENGOBATAN", "PRAKTIK_DOKTER_BERSAMA"]) | models.Q(
                dasar_formulir="FASKES_BARU", jenis_faskes_snapshot="RUMAH_SAKIT"),
                name="kredensial_pratama_jenis_valid"),
            # Faskes baru selalu menyimpan jenis yang dipilih pengguna (salah satu dari lima jenis).
            models.CheckConstraint(condition=~models.Q(dasar_formulir="FASKES_BARU") | models.Q(
                jenis_faskes_snapshot__in=["RUMAH_SAKIT", "KLINIK", "PUSKESMAS", "BALAI_PENGOBATAN",
                                           "PRAKTIK_DOKTER_BERSAMA"]),
                name="kredensial_faskes_baru_jenis_valid"),
            models.UniqueConstraint(fields=["faskes", "periode", "versi"], name="kredensial_faskes_periode_versi_unik"),
            models.CheckConstraint(condition=models.Q(versi__gte=1), name="kredensial_versi_positif"),
            models.CheckConstraint(
                condition=models.Q(status__in=StatusKredensial.values),
                name="kredensial_status_valid",
            ),
        ]

    def __str__(self):
        versi = f" v{self.versi}" if self.versi > 1 else ""
        return f"{self.nama_faskes_snapshot} - {self.periode}{versi}"

    def isi_snapshot(self):
        """Salin nama, kode, dan wilayah dari master faskes yang dirujuk."""
        faskes = self.faskes
        self.nama_faskes_snapshot = faskes.nama_faskes
        self.kode_faskes_snapshot = faskes.kode_faskes
        self.wilayah_snapshot = faskes.wilayah.nama

    def save(self, *args, **kwargs):
        # Snapshot hanya diisi saat dibuat, selalu dari master, sehingga tidak
        # dapat dipasangkan secara manual dengan faskes yang berbeda.
        if self._state.adding:
            self.isi_snapshot()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self._state.adding and self.faskes_id:
            if self.faskes.is_faskes_baru or self.dasar_formulir == "FASKES_BARU":
                # Faskes baru: formulir dipilih pengguna (tanpa routing), hanya untuk entri faskes baru.
                if not (self.faskes.is_faskes_baru and self.dasar_formulir == "FASKES_BARU"):
                    raise ValidationError("Faskes baru hanya dapat dipakai melalui alur faskes baru.")
                return
            # Saklar klasifikasi mati: aturan cakupan rumah sakit lama (pesan sama). Hidup: berdasarkan jenis faskes.
            alasan = alasan_tidak_bisa_dibuat(self.faskes)
            if alasan:
                raise ValidationError(alasan)

    @property
    def is_faskes_baru(self):
        """Dibuat untuk faskes yang tidak ada di daftar master (nama/jenis/formulir dari pengguna, belum diverifikasi)."""
        return self.dasar_formulir == "FASKES_BARU"

    @property
    def kode_sementara(self):
        """Kode "BARU-..." yang dibuat sistem untuk faskes baru (bukan kode isian pengguna dari versi PR #28)."""
        return self.is_faskes_baru and self.kode_faskes_snapshot.upper().startswith(AWALAN_KODE_FASKES_BARU)

    @property
    def label_jenis_faskes_baru(self):
        return LABEL_JENIS_FASKES_BARU.get(self.jenis_faskes_snapshot, "") if self.is_faskes_baru else ""

    @property
    def master_faskes_berubah(self):
        """True bila nama/kode/wilayah master faskes saat ini berbeda dari snapshot."""
        faskes = self.faskes
        return (
            faskes.nama_faskes != self.nama_faskes_snapshot
            or faskes.kode_faskes != self.kode_faskes_snapshot
            or faskes.wilayah.nama != self.wilayah_snapshot
        )

    @property
    def identitas_bisa_diedit(self):
        return self.status in self.STATUS_IDENTITAS_BISA_DIEDIT

    @property
    def formulir_bisa_diedit(self):
        """Isian formulir (identitas, legalitas, dokumen) hanya dapat diubah selama tahap pengisian."""
        return self.status in self.STATUS_IDENTITAS_BISA_DIEDIT

    @property
    def identitas_lengkap(self):
        """True bila seluruh isian wajib Identitas PLKK dan Identitas Pemilik terisi."""
        plkk = getattr(self, "identitas_plkk", None)
        pemilik = getattr(self, "identitas_pemilik", None)
        return bool(plkk and pemilik and not plkk.field_kosong() and not pemilik.field_kosong())


class _IdentitasBase(TimeStampedModel):
    """Perilaku bersama model identitas.

    `FIELD_WAJIB` adalah isian yang harus terisi agar tahap Identitas dianggap
    selesai (saat "Simpan & Lanjutkan"). Menyimpan draft tidak mewajibkan apa pun.
    """

    FIELD_WAJIB = ()

    class Meta:
        abstract = True

    def field_kosong(self):
        """Nama field wajib yang belum terisi."""
        return [nama for nama in self.FIELD_WAJIB if not str(getattr(self, nama) or "").strip()]


class IdentitasPLKK(_IdentitasBase):
    """Bagian "Identitas PLKK" pada formulir resmi.

    Butir "Nama" tidak disimpan di sini: nilainya selalu nama faskes pada
    snapshot Kredensial (lihat properti `nama`). Kode faskes adalah metadata
    sistem dan tidak ada pada formulir resmi.
    """

    FIELD_WAJIB = (
        "alamat",
        "kode_pos",
        "nomor_telepon",
        "npwp",
        "jenis",
        "status_kepemilikan",
        "nama_dokter_penanggung_jawab",
        "nomor_telepon_dokter_penanggung_jawab",
    )

    kredensial = models.OneToOneField(
        Kredensial, verbose_name="kredensial", on_delete=models.CASCADE, related_name="identitas_plkk"
    )
    alamat = models.TextField("Alamat", blank=True)
    # Nomor/kode disimpan sebagai teks apa adanya (bisa berawalan 0, berformat).
    kode_pos = models.CharField("Kode Pos", max_length=10, blank=True, validators=[validasi_mengandung_angka])
    nomor_telepon = models.CharField(
        "Nomor Telepon", max_length=30, blank=True, validators=[validasi_mengandung_angka]
    )
    email = models.EmailField("Alamat e-mail", blank=True)
    npwp = models.CharField("NPWP", max_length=30, blank=True, validators=[validasi_mengandung_angka])
    jenis = models.CharField("Jenis", max_length=30, choices=JenisRumahSakit.choices, blank=True, default="")
    status_kepemilikan = models.CharField(
        "Status Kepemilikan", max_length=30, choices=StatusKepemilikan.choices, blank=True, default=""
    )
    nama_dokter_penanggung_jawab = models.CharField("Nama dokter penanggung jawab", max_length=150, blank=True)
    nomor_telepon_dokter_penanggung_jawab = models.CharField(
        "Nomor telepon dokter penanggung jawab",
        max_length=30,
        blank=True,
        validators=[validasi_mengandung_angka],
    )

    # Pengesahan administratif opsional, terpisah dari isian wajib/scoring.
    FIELD_PENGESAHAN = ("kota_penilaian", "tanggal_penilaian", "tim_penilai", "jabatan_tim", "kepala_kantor")
    kota_penilaian = models.CharField("Nama Kab/Kota", max_length=255, blank=True, default="", db_default="")
    tanggal_penilaian = models.DateField("Tanggal pengesahan", null=True, blank=True)
    tim_penilai = models.CharField("Nama Tim Penilai", max_length=255, blank=True, default="", db_default="")
    jabatan_tim = models.CharField("Jabatan Tim Penilai", max_length=255, blank=True, default="", db_default="")
    kepala_kantor = models.CharField("Nama Kepala Kantor Cabang", max_length=255, blank=True, default="", db_default="")

    def data_pengesahan(self):
        return {name: (value.isoformat() if hasattr(value, "isoformat") else value or "")
                for name in self.FIELD_PENGESAHAN for value in [getattr(self, name)]}

    class Meta:
        verbose_name = "identitas PLKK"
        verbose_name_plural = "identitas PLKK"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(jenis__in=["", *JenisRumahSakit.values]), name="identitasplkk_jenis_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status_kepemilikan__in=["", *StatusKepemilikan.values]),
                name="identitasplkk_kepemilikan_valid",
            ),
        ]

    def __str__(self):
        return f"Identitas PLKK - {self.kredensial}"

    @property
    def nama(self):
        return self.kredensial.nama_faskes_snapshot

    @property
    def kode_faskes(self):
        return self.kredensial.kode_faskes_snapshot


class IdentitasPemilik(_IdentitasBase):
    """Bagian "Identitas Pemilik" pada formulir resmi."""

    FIELD_WAJIB = ("nama_pemilik_pimpinan", "nomor_telepon")

    kredensial = models.OneToOneField(
        Kredensial, verbose_name="kredensial", on_delete=models.CASCADE, related_name="identitas_pemilik"
    )
    nama_pemilik_pimpinan = models.CharField("Nama Pemilik/Pimpinan", max_length=150, blank=True)
    nomor_telepon = models.CharField(
        "Nomor Telepon/Handphone", max_length=30, blank=True, validators=[validasi_mengandung_angka]
    )
    email = models.EmailField("Alamat e-mail", blank=True)

    class Meta:
        verbose_name = "identitas pemilik"
        verbose_name_plural = "identitas pemilik"

    def __str__(self):
        return f"Identitas Pemilik - {self.kredensial}"


class JawabanLegalitas(models.TextChoices):
    """Jawaban butir Aspek Legalitas.

    BELUM_DIJAWAB sengaja menjadi nilai tersendiri (bukan Boolean) agar draft
    dapat membedakan "belum dijawab" dari "Tidak".
    """

    BELUM_DIJAWAB = "BELUM_DIJAWAB", "Belum dijawab"
    YA = "YA", "Ya"
    TIDAK = "TIDAK", "Tidak"


def _field_jawaban(teks):
    return models.CharField(
        teks, max_length=15, choices=JawabanLegalitas.choices, default=JawabanLegalitas.BELUM_DIJAWAB
    )


# Nama field 8 butir Aspek Legalitas, urut sesuai formulir resmi.
ITEM_LEGALITAS = (
    "izin_operasional",
    "surat_izin_praktik",
    "npwp",
    "peserta_bpjs_ketenagakerjaan",
    "dokter_penanggung_jawab_bpjs_ketenagakerjaan",
    "jenis_rumah_sakit_umum_atau_khusus",
    "layanan_rehabilitasi_medik_dasar",
    "tenaga_fisioterapis_atau_terapis_okupasi",
)


class AspekLegalitas(TimeStampedModel):
    """Bagian "A. Aspek Legalitas" pada formulir resmi: tepat 8 butir Ya/Tidak.

    Redaksi butir = verbose_name field (urutan resmi di `ITEM`). Keputusan setiap
    butir dipilih admin; tidak ada yang diisi otomatis dari Identitas. Aturan yang
    mengaitkan butir 1 (Izin Operasional) dan 2 (SIP) dengan dokumen terverifikasi
    ada di `apps/kredensial/legalitas.py`, bukan di model/template.
    """

    ITEM = ITEM_LEGALITAS

    kredensial = models.OneToOneField(
        Kredensial, verbose_name="kredensial", on_delete=models.CASCADE, related_name="aspek_legalitas"
    )
    izin_operasional = _field_jawaban("Surat Izin Operasional")
    surat_izin_praktik = _field_jawaban("Surat Izin Praktik (SIP)")
    npwp = _field_jawaban("Nomor Pokok Wajib Pajak (NPWP)")
    peserta_bpjs_ketenagakerjaan = _field_jawaban("Pekerja terdaftar sebagai Peserta BPJS Ketenagakerjaan")
    dokter_penanggung_jawab_bpjs_ketenagakerjaan = _field_jawaban(
        "Memiliki dokter yang menjadi penanggung jawab pelayanan BPJS Ketenagakerjaan"
    )
    jenis_rumah_sakit_umum_atau_khusus = _field_jawaban("Merupakan jenis rumah sakit umum atau rumah sakit khusus")
    layanan_rehabilitasi_medik_dasar = _field_jawaban(
        "Mampu memberikan layanan rehabilitasi medik dasar (layanan fisioterapi atau layanan okupasi terapi)"
    )
    tenaga_fisioterapis_atau_terapis_okupasi = _field_jawaban(
        "Memiliki tenaga kesehatan berupa fisioterapis atau terapis okupasi"
    )
    diperbarui_oleh = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="terakhir diperbarui oleh",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        verbose_name = "aspek legalitas"
        verbose_name_plural = "aspek legalitas"
        # Nama constraint memakai nomor butir agar tetap pendek (batas identifier PostgreSQL 63).
        constraints = [
            models.CheckConstraint(
                condition=models.Q(**{f"{nama}__in": JawabanLegalitas.values}),
                name=f"aspeklegalitas_butir{nomor}_valid",
            )
            for nomor, nama in enumerate(ITEM_LEGALITAS, start=1)
        ]

    def __str__(self):
        return f"Aspek Legalitas - {self.kredensial}"

    @classmethod
    def label_item(cls, nama):
        return cls._meta.get_field(nama).verbose_name

    def jawaban(self):
        """{nama field: nilai} untuk 8 butir, urut sesuai formulir."""
        return {nama: getattr(self, nama) for nama in self.ITEM}

    def belum_dijawab(self):
        return [nama for nama, nilai in self.jawaban().items() if nilai == JawabanLegalitas.BELUM_DIJAWAB]


class PercobaanPinHapus(models.Model):
    """Satu percobaan PIN hapus draft (mode tanpa login), untuk rate limiting LINTAS instance serverless.

    Disimpan di database (penyimpanan bersama), bukan di memori proses. Tidak ada PIN, IP mentah, maupun data
    kredensial yang disimpan: `kunci` = HMAC-SHA256 alamat klien dengan SECRET_KEY. Baris lama dibersihkan otomatis
    (apps.kredensial.pin). Sengaja tanpa relasi ke Kredensial agar tidak memengaruhi penghapusan.
    """

    waktu = models.DateTimeField("waktu percobaan", db_index=True)
    kunci = models.CharField("kunci klien (HMAC)", max_length=64, db_index=True)

    class Meta:
        verbose_name = "percobaan PIN hapus"
        verbose_name_plural = "percobaan PIN hapus"

    def __str__(self):
        return f"Percobaan PIN {self.waktu:%Y-%m-%d %H:%M:%S}"
