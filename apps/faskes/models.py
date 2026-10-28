from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from apps.core.models import TimeStampedModel


class ScopeRumahSakit(models.TextChoices):
    """Klasifikasi apakah sebuah faskes termasuk cakupan Kredensial PLKK Rumah Sakit.

    Dataset sumber tidak memiliki kolom jenis faskes yang dapat dipercaya dan
    klasifikasi tidak boleh ditebak dari kata kunci pada nama, sehingga semua
    faskes diawali BELUM_DIVERIFIKASI dan ditetapkan oleh admin.
    """

    RUMAH_SAKIT = "RUMAH_SAKIT", "Rumah sakit"
    NON_RUMAH_SAKIT = "NON_RUMAH_SAKIT", "Bukan rumah sakit"
    BELUM_DIVERIFIKASI = "BELUM_DIVERIFIKASI", "Belum diverifikasi"


class JenisFaskes(models.TextChoices):
    """Jenis faskes yang menentukan formulir kredensial (lihat apps/faskes/klasifikasi.py).

    Sama seperti `ScopeRumahSakit`, master sumber tidak memiliki kolom jenis faskes, sehingga semua faskes
    diawali BELUM_DIVERIFIKASI. Nilai lain HANYA ditetapkan petugas berwenang (login + izin eksplisit) dan setiap
    perubahan tercatat di LogKlasifikasiFaskes. Tidak pernah ditebak dari nama faskes maupun pola kode.
    """

    RUMAH_SAKIT = "RUMAH_SAKIT", "Rumah sakit"
    KLINIK = "KLINIK", "Klinik"
    PUSKESMAS = "PUSKESMAS", "Puskesmas"
    BALAI_PENGOBATAN = "BALAI_PENGOBATAN", "Balai pengobatan"
    PRAKTIK_DOKTER_BERSAMA = "PRAKTIK_DOKTER_BERSAMA", "Praktik dokter bersama"
    LAINNYA = "LAINNYA", "Lainnya"
    BELUM_DIVERIFIKASI = "BELUM_DIVERIFIKASI", "Belum diverifikasi"


# Jenis yang sudah ditetapkan petugas dan BUKAN rumah sakit. Tidak pernah boleh memakai formulir RS, apa pun nilai
# `scope_rumah_sakit` (yang bisa saja diubah terpisah dari klasifikasi) dan apa pun saklar klasifikasi.
JENIS_BUKAN_RS = frozenset(
    jenis for jenis in JenisFaskes.values if jenis not in (JenisFaskes.RUMAH_SAKIT, JenisFaskes.BELUM_DIVERIFIKASI)
)


class SumberFaskes(models.TextChoices):
    """Asal baris Faskes.

    MASTER = master resmi (import file master / data demo). FASKES_BARU = faskes yang tidak ada di daftar master dan
    diketik pengguna saat membuat kredensial (apps.faskes.faskes_baru): nama diisi pengguna, kode sementara "BARU-..."
    dari sistem (entri dari versi PR #28 mungkin berkode isian pengguna), tidak pernah tampil di dropdown master, tidak
    pernah dianggap terverifikasi, dan tidak menjadi master resmi.
    """

    MASTER = "MASTER", "Master faskes"
    FASKES_BARU = "FASKES_BARU", "Faskes Baru / Belum Diverifikasi"


# Awalan kode sementara faskes baru. Dicadangkan: kode master resmi tidak pernah boleh memakainya (CHECK constraint di
# bawah + validasi import), sehingga kode sementara tidak dapat bertabrakan dengan kode resmi.
AWALAN_KODE_FASKES_BARU = "BARU-"


def scope_eligible(scope):
    """Apakah faskes dengan `scope` ini boleh dipakai membuat Kredensial PLKK Rumah Sakit.

    RUMAH_SAKIT selalu boleh; NON_RUMAH_SAKIT tidak pernah. BELUM_DIVERIFIKASI
    boleh selama settings.KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI aktif (default);
    nonaktifkan setelah seluruh faskes terverifikasi untuk mode ketat.
    """
    if scope == ScopeRumahSakit.RUMAH_SAKIT:
        return True
    if scope == ScopeRumahSakit.BELUM_DIVERIFIKASI:
        return settings.KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI
    return False


# Wilayah fiktif buatan `seed_demo` (deployment demo). Barisnya tetap tersimpan (kredensial demo lama tetap dapat dibuka),
# tetapi tidak ditawarkan pada pilihan Wilayah / Kanwil dan tidak dihitung pada statistik dashboard.
NAMA_WILAYAH_DEMO = "DEMO (Data Fiktif)"


class WilayahQuerySet(models.QuerySet):
    def pilihan(self):
        """Wilayah yang ditawarkan pada pilihan Wilayah / Kanwil: tanpa wilayah demo fiktif."""
        return self.exclude(nama__iexact=NAMA_WILAYAH_DEMO)


class Wilayah(TimeStampedModel):
    """Wilayah / Kanwil asal master faskes (mis. "DKI JAKARTA", "JATIM", "SUMBAGUT").

    Tidak ada daftar wilayah yang di-hardcode: wilayah baru cukup ditambahkan
    sebagai baris baru (lewat import atau admin). Master terbaru memuat 11 Kanwil.
    """

    nama = models.CharField("nama", max_length=100)

    objects = WilayahQuerySet.as_manager()

    class Meta:
        ordering = ["nama"]
        verbose_name = "wilayah"
        verbose_name_plural = "wilayah"
        constraints = [
            # "DKI JAKARTA" dan "dki jakarta" dianggap wilayah yang sama.
            models.UniqueConstraint(Lower("nama"), name="faskes_wilayah_nama_unik"),
        ]

    def __str__(self):
        return self.nama


class KantorCabang(TimeStampedModel):
    """Kantor Cabang (kolom `nama_kantor` pada master) di bawah satu wilayah/Kanwil.

    Hirarki master: Wilayah -> Kantor Cabang -> Faskes. Nama kantor unik per wilayah
    (tanpa membedakan huruf besar/kecil); kantor dengan nama sama di wilayah berbeda
    adalah dua baris berbeda.
    """

    wilayah = models.ForeignKey(Wilayah, verbose_name="wilayah", on_delete=models.PROTECT, related_name="kantor_cabang")
    nama = models.CharField("nama kantor cabang", max_length=100)

    class Meta:
        ordering = ["nama"]
        verbose_name = "kantor cabang"
        verbose_name_plural = "kantor cabang"
        constraints = [
            models.UniqueConstraint("wilayah", Lower("nama"), name="faskes_kantor_wilayah_nama_unik"),
        ]

    def __str__(self):
        return self.nama


class FaskesQuerySet(models.QuerySet):
    def master(self):
        """Hanya master resmi (tanpa entri faskes baru yang diketik pengguna)."""
        return self.filter(sumber=SumberFaskes.MASTER)

    def faskes_baru(self):
        return self.filter(sumber=SumberFaskes.FASKES_BARU)

    def eligible_kredensial_rs(self):
        """Faskes yang boleh dipakai membuat Kredensial PLKK Rumah Sakit."""
        return self.filter(
            scope_rumah_sakit__in=[scope for scope in ScopeRumahSakit.values if scope_eligible(scope)]
        )

    def pilihan_kredensial(self):
        """Faskes yang ditampilkan di dropdown "Buat Kredensial Baru".

        Saklar KLASIFIKASI_FASKES_AKTIF mati (default): sama seperti sebelumnya (`eligible_kredensial_rs`), kecuali
        faskes yang sudah ditetapkan berjenis non-RS (JENIS_BUKAN_RS) yang tidak pernah ditampilkan.
        Saklar hidup: SEMUA faskes ditampilkan beserta jenisnya, agar faskes yang belum diverifikasi terlihat dan
        dapat diklasifikasikan petugas berwenang; boleh/tidaknya dibuat kredensial diputuskan server
        (apps.faskes.klasifikasi.alasan_tidak_bisa_dibuat), bukan oleh isi dropdown.
        Entri faskes baru (sumber FASKES_BARU) tidak pernah ditampilkan: dropdown hanya berisi master.
        """
        if settings.KLASIFIKASI_FASKES_AKTIF:
            return self.master()
        return self.master().eligible_kredensial_rs().exclude(jenis_faskes__in=JENIS_BUKAN_RS)


class Faskes(TimeStampedModel):
    """Master fasilitas kesehatan.

    Identitas faskes adalah `kode_faskes` (KODE PLKK): pada master terbaru kode unik
    di seluruh 11 Kanwil, sehingga kode dipakai sebagai kunci utama import/rekonsiliasi
    (nama faskes tidak pernah dipakai sebagai kunci). Kode disimpan sebagai teks apa
    adanya karena merupakan identifier, bukan angka. Import ulang tidak membuat baris ganda.

    `kantor` (Kantor Cabang) wajib untuk faskes yang ada di master terbaru. Kosong (NULL)
    hanya pada faskes lama yang tidak ada di master terbaru: record dipertahankan demi
    histori kredensial, tetapi tidak muncul di dropdown pembuatan kredensial.

    Master memuat semua faskes dari sumber (termasuk yang bukan rumah sakit);
    `scope_rumah_sakit` memisahkan master dari faskes yang eligible untuk
    form kredensial rumah sakit. Record tidak pernah dihapus karena klasifikasi.

    `sumber` memisahkan master resmi dari entri "faskes baru" yang diketik pengguna (lihat SumberFaskes): seluruh
    tampilan/laporan/import master memakai `Faskes.objects.master()`.
    """

    objects = FaskesQuerySet.as_manager()

    wilayah = models.ForeignKey(
        Wilayah,
        verbose_name="wilayah",
        on_delete=models.PROTECT,
        related_name="faskes",
    )
    kantor = models.ForeignKey(
        KantorCabang,
        verbose_name="kantor cabang",
        on_delete=models.PROTECT,
        related_name="faskes",
        null=True,
        blank=True,
        help_text="Kosong hanya untuk faskes lama yang tidak ada di master terbaru.",
    )
    kode_faskes = models.CharField("kode faskes", max_length=30)
    nama_faskes = models.CharField("nama faskes", max_length=255)
    scope_rumah_sakit = models.CharField(
        "cakupan rumah sakit",
        max_length=20,
        choices=ScopeRumahSakit.choices,
        default=ScopeRumahSakit.BELUM_DIVERIFIKASI,
        db_index=True,
        help_text="Ditetapkan admin. Import ulang tidak mengubah nilai ini.",
    )
    jenis_faskes = models.CharField(
        "jenis faskes",
        max_length=30,
        choices=JenisFaskes.choices,
        default=JenisFaskes.BELUM_DIVERIFIKASI,
        # Default juga di DATABASE: insert yang tidak menyebut kolom ini (kode versi lama yang masih berjalan setelah
        # migrate, sebelum deploy; model historis migrasi) tetap menghasilkan BELUM_DIVERIFIKASI, bukan galat NOT NULL.
        db_default=JenisFaskes.BELUM_DIVERIFIKASI,
        db_index=True,
        help_text=(
            "Hanya diubah lewat klasifikasi oleh petugas berwenang (tercatat di log klasifikasi). "
            "Import ulang tidak mengubah nilai ini."
        ),
    )
    sumber = models.CharField(
        "sumber data",
        max_length=20,
        choices=SumberFaskes.choices,
        default=SumberFaskes.MASTER,
        # Default di database: insert kode versi lama (sebelum deploy) dan import master tetap menghasilkan MASTER.
        db_default=SumberFaskes.MASTER,
        db_index=True,
        editable=False,
        help_text="FASKES_BARU = diketik pengguna karena tidak ada di daftar master; bukan master resmi.",
    )

    class Meta:
        ordering = ["nama_faskes"]
        verbose_name = "faskes"
        verbose_name_plural = "faskes"
        permissions = [("klasifikasi_jenis_faskes", "Dapat mengklasifikasikan jenis faskes")]
        constraints = [
            models.UniqueConstraint(fields=["kode_faskes"], name="faskes_kode_unik_nasional"),
            models.CheckConstraint(
                condition=models.Q(scope_rumah_sakit__in=ScopeRumahSakit.values),
                name="faskes_scope_rumah_sakit_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(jenis_faskes__in=JenisFaskes.values),
                name="faskes_jenis_faskes_valid",
            ),
            models.CheckConstraint(condition=models.Q(sumber__in=SumberFaskes.values), name="faskes_sumber_valid"),
            # Kode master resmi tidak pernah berawalan kode sementara "BARU-" (milik entri faskes baru lama). Kode faskes
            # baru diisi pengguna; keunikannya dijaga constraint kode nasional di atas + validasi aplikasi (tanpa beda
            # huruf besar/kecil).
            models.CheckConstraint(
                condition=models.Q(sumber=SumberFaskes.FASKES_BARU)
                | ~models.Q(kode_faskes__istartswith=AWALAN_KODE_FASKES_BARU),
                name="faskes_master_bukan_kode_sementara",
            ),
            # Faskes baru tidak pernah terverifikasi/terklasifikasi dan selalu terikat ke satu Kantor Cabang.
            models.CheckConstraint(
                condition=~models.Q(sumber=SumberFaskes.FASKES_BARU)
                | models.Q(
                    jenis_faskes=JenisFaskes.BELUM_DIVERIFIKASI,
                    scope_rumah_sakit=ScopeRumahSakit.BELUM_DIVERIFIKASI,
                    kantor__isnull=False,
                ),
                name="faskes_baru_belum_diverifikasi",
            ),
            # Satu entri faskes baru per Kantor Cabang + nama (tanpa membedakan huruf besar/kecil): faskes baru yang sama
            # pada periode lain memakai entri dan kode sementara yang sama.
            models.UniqueConstraint(
                "kantor",
                Lower("nama_faskes"),
                condition=models.Q(sumber=SumberFaskes.FASKES_BARU),
                name="faskes_baru_kantor_nama_unik",
            ),
        ]
        indexes = [
            # Dropdown faskes: filter per wilayah, urut nama.
            models.Index(fields=["wilayah", "nama_faskes"], name="faskes_wilayah_nama_idx"),
            # Dropdown faskes per Kantor Cabang, urut nama.
            models.Index(fields=["kantor", "nama_faskes"], name="faskes_kantor_nama_idx"),
        ]

    def __str__(self):
        return f"{self.nama_faskes} ({self.kode_faskes})"

    def clean(self):
        super().clean()
        if self.kantor_id and self.wilayah_id and self.kantor.wilayah_id != self.wilayah_id:
            raise ValidationError({"kantor": "Kantor cabang harus berada pada wilayah yang sama dengan faskes."})

    @property
    def eligible_kredensial_rs(self):
        return scope_eligible(self.scope_rumah_sakit)

    @property
    def is_faskes_baru(self):
        return self.sumber == SumberFaskes.FASKES_BARU

    def label_pilihan(self, nama_ganda):
        """Label dropdown: nama saja, atau nama + kode bila nama dipakai >1 faskes."""
        return str(self) if self.nama_faskes.lower() in nama_ganda else self.nama_faskes


def nama_faskes_ganda(queryset):
    """Nama faskes (huruf kecil) yang dipakai lebih dari satu faskes dalam queryset.

    Contoh di data DKI Jakarta: "RS TEBET" memiliki dua kode berbeda, sehingga
    di dropdown keduanya perlu dibedakan dengan kodenya.
    """
    return set(
        queryset.order_by()
        .annotate(_nama=Lower("nama_faskes"))
        .values("_nama")
        .annotate(_jumlah=models.Count("pk"))
        .filter(_jumlah__gt=1)
        .values_list("_nama", flat=True)
    )


class LogKlasifikasiAppendOnlyError(Exception):
    """Log klasifikasi bersifat append-only: baris tidak pernah diubah atau dihapus lewat aplikasi."""


def _tolak_ubah_log(aksi):
    raise LogKlasifikasiAppendOnlyError(
        f"Log klasifikasi faskes bersifat append-only: {aksi} tidak diizinkan. Perubahan baru dicatat sebagai baris baru."
    )


class LogKlasifikasiQuerySet(models.QuerySet):
    """Hanya membaca dan membuat baris baru; jalur ubah/hapus massal ditolak (pola sama dengan apps.documents)."""

    def update(self, **kwargs):
        _tolak_ubah_log("update massal")

    def bulk_update(self, objs, fields, batch_size=None):
        _tolak_ubah_log("bulk_update")

    def update_or_create(self, defaults=None, create_defaults=None, **kwargs):
        _tolak_ubah_log("update_or_create")

    def delete(self):
        _tolak_ubah_log("hapus")

    def bulk_create(self, objs, *args, update_conflicts=False, **kwargs):
        if update_conflicts:
            _tolak_ubah_log("bulk_create dengan update_conflicts (upsert)")
        return super().bulk_create(objs, *args, update_conflicts=False, **kwargs)


class LogKlasifikasiFaskes(models.Model):
    """Jejak audit setiap perubahan `Faskes.jenis_faskes` (dan `scope_rumah_sakit` yang ikut diselaraskan).

    APPEND-ONLY: satu baris per perubahan, tidak pernah diubah/dihapus, sehingga riwayat tetap utuh walau master
    diklasifikasikan ulang. Kode/nama faskes dan username/email petugas DISALIN saat perubahan (snapshot) agar
    catatan tetap bermakna bila master atau akun berubah. Faskes dan petugas memakai PROTECT: keduanya tidak dapat
    dihapus selama memiliki log.

    `aktor` selalu pengguna yang login pada sesi server (request.user), tidak pernah dari isian form; perubahan
    tanpa aktor yang pasti ditolak (apps.faskes.klasifikasi).
    """

    objects = LogKlasifikasiQuerySet.as_manager()

    faskes = models.ForeignKey(
        Faskes, verbose_name="faskes", on_delete=models.PROTECT, related_name="log_klasifikasi"
    )
    kode_faskes = models.CharField("kode faskes (saat perubahan)", max_length=30)
    nama_faskes = models.CharField("nama faskes (saat perubahan)", max_length=255)
    jenis_sebelum = models.CharField("jenis sebelum", max_length=30, choices=JenisFaskes.choices)
    jenis_sesudah = models.CharField("jenis sesudah", max_length=30, choices=JenisFaskes.choices)
    scope_sebelum = models.CharField("cakupan rumah sakit sebelum", max_length=20, choices=ScopeRumahSakit.choices)
    scope_sesudah = models.CharField("cakupan rumah sakit sesudah", max_length=20, choices=ScopeRumahSakit.choices)
    alasan = models.TextField("alasan perubahan")
    dasar_verifikasi = models.CharField(
        "sumber/dasar verifikasi", max_length=255, blank=True, help_text="Mis. nomor izin operasional, surat, atau dokumen."
    )
    aktor = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="petugas", on_delete=models.PROTECT, related_name="+"
    )
    aktor_username = models.CharField("username petugas (saat perubahan)", max_length=150)
    aktor_email = models.CharField("email petugas (saat perubahan)", max_length=254, blank=True)
    asal = models.CharField("asal perubahan", max_length=50, help_text="Halaman/alur tempat klasifikasi dilakukan.")
    waktu = models.DateTimeField("waktu perubahan", default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-waktu", "-pk"]
        verbose_name = "log klasifikasi faskes"
        verbose_name_plural = "log klasifikasi faskes"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(jenis_sebelum__in=JenisFaskes.values), name="logklasifikasi_jenis_sebelum_valid"
            ),
            # Klasifikasi selalu menetapkan jenis yang pasti (tidak pernah kembali ke "belum diverifikasi").
            models.CheckConstraint(
                condition=models.Q(jenis_sesudah__in=JenisFaskes.values) & ~models.Q(jenis_sesudah=JenisFaskes.BELUM_DIVERIFIKASI),
                name="logklasifikasi_jenis_sesudah_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(jenis_sesudah=models.F("jenis_sebelum")), name="logklasifikasi_jenis_berubah"
            ),
            models.CheckConstraint(
                condition=models.Q(scope_sebelum__in=ScopeRumahSakit.values, scope_sesudah__in=ScopeRumahSakit.values),
                name="logklasifikasi_scope_valid",
            ),
            models.CheckConstraint(condition=~models.Q(alasan=""), name="logklasifikasi_alasan_wajib"),
            models.CheckConstraint(condition=~models.Q(aktor_username=""), name="logklasifikasi_aktor_wajib"),
        ]

    def __str__(self):
        return f"{self.kode_faskes}: {self.get_jenis_sebelum_display()} -> {self.get_jenis_sesudah_display()}"

    def save(self, *args, force_insert=False, **kwargs):
        if not self._state.adding:
            _tolak_ubah_log("ubah")
        super().save(*args, force_insert=True, **kwargs)

    def delete(self, *args, **kwargs):
        _tolak_ubah_log("hapus")


class AksiIzinKlasifikasi(models.TextChoices):
    BERI = "BERI", "Beri izin"
    CABUT = "CABUT", "Cabut izin"


class LogIzinKlasifikasi(models.Model):
    """Jejak audit pemberian/pencabutan izin `faskes.klasifikasi_jenis_faskes` lewat `manage.py kelola_izin_klasifikasi`.

    APPEND-ONLY (pola sama dengan LogKlasifikasiFaskes). /admin tidak dipasang, jadi command adalah satu-satunya jalur
    aplikasi untuk mengubah izin ini. Username/email petugas disalin saat perubahan; operator dan referensi persetujuan
    diisi pelaksana command (bukan bukti identitas kriptografis: persetujuan sendiri tercatat di luar aplikasi).
    """

    objects = LogKlasifikasiQuerySet.as_manager()

    aksi = models.CharField("aksi", max_length=10, choices=AksiIzinKlasifikasi.choices)
    petugas = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="petugas", on_delete=models.PROTECT, related_name="+"
    )
    petugas_username = models.CharField("username petugas (saat perubahan)", max_length=150)
    petugas_email = models.CharField("email petugas (saat perubahan)", max_length=254)
    alasan = models.TextField("alasan")
    persetujuan = models.CharField("referensi persetujuan", max_length=255)
    operator = models.CharField("operator pelaksana", max_length=150)
    waktu = models.DateTimeField("waktu perubahan", default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-waktu", "-pk"]
        verbose_name = "log izin klasifikasi"
        verbose_name_plural = "log izin klasifikasi"
        constraints = [
            models.CheckConstraint(condition=models.Q(aksi__in=AksiIzinKlasifikasi.values), name="logizin_aksi_valid"),
            models.CheckConstraint(condition=~models.Q(alasan=""), name="logizin_alasan_wajib"),
            models.CheckConstraint(condition=~models.Q(persetujuan=""), name="logizin_persetujuan_wajib"),
            models.CheckConstraint(condition=~models.Q(operator=""), name="logizin_operator_wajib"),
            models.CheckConstraint(condition=~models.Q(petugas_username=""), name="logizin_petugas_wajib"),
        ]

    def __str__(self):
        return f"{self.get_aksi_display()}: {self.petugas_username}"

    def save(self, *args, force_insert=False, **kwargs):
        if not self._state.adding:
            _tolak_ubah_log("ubah")
        super().save(*args, force_insert=True, **kwargs)

    def delete(self, *args, **kwargs):
        _tolak_ubah_log("hapus")
