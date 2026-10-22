from django import forms
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.faskes import klasifikasi
from apps.faskes.models import Faskes, KantorCabang, Wilayah, nama_faskes_ganda

from . import legalitas
from .models import (
    PERIODE_MAX,
    PERIODE_MIN,
    AspekLegalitas,
    IdentitasPemilik,
    IdentitasPLKK,
    JawabanLegalitas,
    JenisRumahSakit,
    Kredensial,
    StatusKepemilikan,
)


class FaskesChoiceField(forms.ModelChoiceField):
    nama_ganda = frozenset()

    def label_from_instance(self, obj):
        return obj.label_pilihan(self.nama_ganda)


class FaskesSelect(forms.Select):
    """Select faskes yang menyertakan kode faskes pada atribut data-kode tiap opsi.

    Saklar klasifikasi hidup: juga jenis faskes (data-jenis-label, data-terverifikasi, data-keterangan) dan, hanya bila
    `boleh_klasifikasi`, data-url-klasifikasi; sama dengan isi API dropdown (halaman dikirim ulang karena galat validasi).
    Atribut ini hanya tampilan: boleh/tidaknya membuat kredensial dan mengklasifikasi selalu diputuskan server.
    """

    boleh_klasifikasi = False

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        instance = getattr(value, "instance", None)
        if instance is not None:
            option["attrs"]["data-kode"] = instance.kode_faskes
            if klasifikasi.fitur_aktif():
                info = klasifikasi.info_jenis(instance)
                option["attrs"]["data-jenis-label"] = info["jenis_label"]
                option["attrs"]["data-terverifikasi"] = "1" if info["terverifikasi"] else "0"
                option["attrs"]["data-keterangan"] = info["keterangan"]
                if self.boleh_klasifikasi:
                    option["attrs"]["data-url-klasifikasi"] = reverse("faskes:klasifikasi", args=[instance.pk])
        return option


class KredensialBaruForm(forms.Form):
    """Langkah awal kredensial: pilih wilayah, kantor cabang, faskes, dan periode.

    Hirarki master: Wilayah -> Kantor Cabang -> Faskes -> Kode. Tiap tingkat HANYA menerima pilihan yang berada
    di bawah tingkat sebelumnya (queryset dibatasi di server), sehingga POST manual dengan kombinasi tidak
    sah (kantor milik wilayah lain, faskes milik kantor lain) ditolak walau JavaScript dilewati.

    Kode faskes bukan input bebas: nilainya selalu diambil dari master faskes yang dipilih. Field `kode_faskes`
    hanya untuk verifikasi (dikirim oleh halaman, readonly); bila terisi dan tidak sama dengan kode faskes
    terpilih, form ditolak.
    Hanya faskes yang eligible untuk Kredensial PLKK Rumah Sakit yang dapat dipilih (saklar KLASIFIKASI_FASKES_AKTIF
    mati). Saklar hidup: semua faskes tampil dengan jenisnya, dan hanya jenis yang terverifikasi dengan formulir
    tersedia yang lolos validasi (apps.faskes.klasifikasi).
    """

    wilayah = forms.ModelChoiceField(
        label="Wilayah / Kanwil",
        queryset=Wilayah.objects.all(),
        empty_label="-- Pilih wilayah --",
    )
    kantor = forms.ModelChoiceField(
        label="Kantor Cabang",
        queryset=KantorCabang.objects.none(),
        empty_label="-- Pilih kantor cabang --",
        error_messages={"invalid_choice": "Kantor cabang tidak ditemukan pada wilayah yang dipilih."},
    )
    faskes = FaskesChoiceField(
        label="Nama Faskes",
        queryset=Faskes.objects.none(),
        empty_label="-- Pilih faskes --",
        widget=FaskesSelect,
        error_messages={
            "invalid_choice": "Faskes tidak ditemukan pada kantor cabang yang dipilih, atau ditandai bukan rumah sakit."
        },
    )
    kode_faskes = forms.CharField(label="Kode Faskes", required=False, max_length=30)
    periode = forms.IntegerField(
        label="Periode (Tahun)",
        min_value=PERIODE_MIN,
        max_value=PERIODE_MAX,
    )

    # Diisi bila faskes + periode sudah memiliki kredensial (untuk tautan di template).
    kredensial_ada = None

    def __init__(self, *args, boleh_klasifikasi=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["faskes"].widget.boleh_klasifikasi = boleh_klasifikasi
        self.fields["periode"].initial = timezone.localdate().year

        if self.is_bound:
            wilayah_id = self.data.get(self.add_prefix("wilayah"))
            kantor_id = self.data.get(self.add_prefix("kantor"))
        else:
            wilayah_id = self.initial.get("wilayah") or self._satu_satunya_wilayah()
            kantor_id = self.initial.get("kantor")
            self.fields["wilayah"].initial = wilayah_id

        # Kantor cabang hanya dari wilayah terpilih; faskes hanya dari kombinasi wilayah + kantor terpilih (dan
        # eligible). Selain itu otomatis ditolak sebagai pilihan tidak valid.
        if _id_valid(wilayah_id):
            self.fields["kantor"].queryset = KantorCabang.objects.filter(wilayah_id=int(wilayah_id)).order_by("nama")
            if _id_valid(kantor_id):
                di_kantor = Faskes.objects.filter(wilayah_id=int(wilayah_id), kantor_id=int(kantor_id))
                self.fields["faskes"].queryset = di_kantor.pilihan_kredensial().order_by("nama_faskes", "kode_faskes")
                # Duplikat nama dihitung dari seluruh master AKTIF wilayah (tanpa faskes legacy yang tidak
                # ditampilkan) agar label tidak berubah-ubah karena klasifikasi faskes lain atau pemilihan kantor.
                self.fields["faskes"].nama_ganda = nama_faskes_ganda(
                    Faskes.objects.filter(wilayah_id=int(wilayah_id), kantor__isnull=False)
                )

    @staticmethod
    def _satu_satunya_wilayah():
        ids = list(Wilayah.objects.values_list("pk", flat=True)[:2])
        return ids[0] if len(ids) == 1 else None

    def clean(self):
        cleaned = super().clean()
        wilayah, kantor = cleaned.get("wilayah"), cleaned.get("kantor")
        faskes, periode = cleaned.get("faskes"), cleaned.get("periode")

        # Pertahanan berlapis (queryset sudah membatasi): rantai master harus konsisten.
        if kantor and wilayah and kantor.wilayah_id != wilayah.pk:
            self.add_error("kantor", "Kantor cabang tidak ditemukan pada wilayah yang dipilih.")
            return cleaned
        if faskes and (faskes.wilayah_id != getattr(wilayah, "pk", None) or faskes.kantor_id != getattr(kantor, "pk", None)):
            self.add_error("faskes", "Faskes tidak ditemukan pada kantor cabang yang dipilih, atau ditandai bukan rumah sakit.")
            return cleaned
        kode = (cleaned.get("kode_faskes") or "").strip()
        if faskes and kode and kode != faskes.kode_faskes:
            self.add_error("kode_faskes", "Kode faskes tidak sesuai dengan faskes yang dipilih.")
            return cleaned
        if faskes and klasifikasi.fitur_aktif():
            # Dropdown menampilkan semua jenis; jenis yang belum diverifikasi / belum punya formulir ditolak di sini
            # (dan sekali lagi di services.buat_kredensial dengan baris faskes terkunci).
            alasan = klasifikasi.alasan_tidak_bisa_dibuat(faskes)
            if alasan:
                self.add_error("faskes", alasan)
                return cleaned

        if faskes and periode:
            ada = Kredensial.objects.filter(faskes=faskes, periode=periode).order_by("-versi").first()
            if ada is not None:
                self.kredensial_ada = ada
                raise ValidationError(
                    f"Kredensial untuk faskes ini pada periode {periode} sudah ada (versi {ada.versi}). "
                    "Pembuatan revisi belum tersedia pada tahap ini.",
                    code="sudah_ada",
                )
        return cleaned


def _id_valid(nilai):
    """Nilai id berupa angka desimal positif yang masuk akal (bukan teks bebas)."""
    return bool(nilai) and str(nilai).isdecimal() and 0 < int(nilai) < 2**63


class _IdentitasForm(forms.ModelForm):
    """Dasar form identitas.

    Menyimpan draft (`lengkap=False`) tidak mewajibkan isian apa pun; "Simpan &
    Lanjutkan" (`lengkap=True`) mewajibkan `Model.FIELD_WAJIB`. Format tetap
    divalidasi di kedua mode (mis. e-mail yang diisi harus valid).
    """

    # Atribut required HTML dimatikan agar tombol Simpan Draft tidak diblok browser.
    use_required_attribute = False

    def __init__(self, *args, lengkap=False, **kwargs):
        super().__init__(*args, **kwargs)
        wajib = set(self._meta.model.FIELD_WAJIB)
        for nama, field in self.fields.items():
            field.wajib_lanjut = nama in wajib  # dipakai template untuk tanda *
            field.required = lengkap and nama in wajib


class IdentitasPLKKForm(_IdentitasForm):
    # Pilihan resmi saja, tanpa opsi kosong.
    jenis = forms.ChoiceField(
        label=IdentitasPLKK._meta.get_field("jenis").verbose_name,
        choices=JenisRumahSakit.choices,
        widget=forms.RadioSelect,
        required=False,
    )
    status_kepemilikan = forms.ChoiceField(
        label=IdentitasPLKK._meta.get_field("status_kepemilikan").verbose_name,
        choices=StatusKepemilikan.choices,
        widget=forms.RadioSelect,
        required=False,
    )

    class Meta:
        model = IdentitasPLKK
        fields = [
            "alamat",
            "kode_pos",
            "nomor_telepon",
            "email",
            "npwp",
            "jenis",
            "status_kepemilikan",
            "nama_dokter_penanggung_jawab",
            "nomor_telepon_dokter_penanggung_jawab",
        ]
        widgets = {
            "alamat": forms.Textarea(attrs={"rows": 3}),
            "kode_pos": forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
            "nomor_telepon": forms.TextInput(attrs={"type": "tel", "autocomplete": "off"}),
            "email": forms.EmailInput(attrs={"autocomplete": "off"}),
            "npwp": forms.TextInput(attrs={"autocomplete": "off"}),
            "nomor_telepon_dokter_penanggung_jawab": forms.TextInput(attrs={"type": "tel", "autocomplete": "off"}),
        }


class IdentitasPemilikForm(_IdentitasForm):
    class Meta:
        model = IdentitasPemilik
        fields = ["nama_pemilik_pimpinan", "nomor_telepon", "email"]
        widgets = {
            "nomor_telepon": forms.TextInput(attrs={"type": "tel", "autocomplete": "off"}),
            "email": forms.EmailInput(attrs={"autocomplete": "off"}),
        }


ID_FORM_LEGALITAS = "form-legalitas"


class JawabanRadioSelect(forms.RadioSelect):
    """Radio Ya/Tidak yang dapat menonaktifkan opsi tertentu (mis. Ya untuk izin kedaluwarsa).

    Opsi nonaktif tidak pernah tampil terpilih. Ini hanya bantuan tampilan: backend
    (form.clean dan legalitas.simpan_legalitas) tetap menolak nilai tersebut.
    """

    def __init__(self, *args, opsi_nonaktif=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.opsi_nonaktif = set(opsi_nonaktif)

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if value in self.opsi_nonaktif:
            option["attrs"]["disabled"] = True
            option["attrs"].pop("checked", None)
            option["selected"] = False
        return option


class AspekLegalitasForm(forms.Form):
    """8 butir Aspek Legalitas (Ya/Tidak). Tidak memilih = BELUM_DIJAWAB.

    - Simpan Draft (`lengkap=False`): boleh belum dijawab; YA untuk izin kedaluwarsa tetap ditolak.
    - Simpan & Lanjutkan (`lengkap=True`): 8 butir wajib dan aturan dokumen butir 1-2 berlaku.
    Aturan ada di `apps/kredensial/legalitas.py`; form hanya memetakan errornya ke butir terkait.
    Input radio memakai atribut HTML `form=` agar dapat diletakkan di kartu butir bersama
    form upload/konfirmasi dokumen tanpa form bersarang.
    """

    prefix = "legalitas"
    use_required_attribute = False

    def __init__(self, data=None, *, kredensial, aspek, lengkap=False, evaluasi, tanggal_acuan=None, **kwargs):
        super().__init__(data, **kwargs)
        self.kredensial = kredensial
        self.lengkap = lengkap
        self.evaluasi = evaluasi
        self.tanggal_acuan = tanggal_acuan
        pilihan = [(JawabanLegalitas.YA, JawabanLegalitas.YA.label), (JawabanLegalitas.TIDAK, JawabanLegalitas.TIDAK.label)]
        for nama in AspekLegalitas.ITEM:
            tersimpan = getattr(aspek, nama)
            hasil = evaluasi.get(nama)
            self.fields[nama] = forms.ChoiceField(
                label=AspekLegalitas.label_item(nama),
                choices=pilihan,
                required=lengkap,
                initial=None if tersimpan == JawabanLegalitas.BELUM_DIJAWAB else tersimpan,
                widget=JawabanRadioSelect(
                    attrs={"form": ID_FORM_LEGALITAS},
                    opsi_nonaktif={JawabanLegalitas.YA} if hasil and hasil.ya_dilarang else (),
                ),
                error_messages={"required": legalitas.PESAN_WAJIB, "invalid_choice": "Pilihan tidak valid."},
            )

    def jawaban(self):
        return {nama: self.cleaned_data.get(nama) or JawabanLegalitas.BELUM_DIJAWAB for nama in AspekLegalitas.ITEM}

    def clean(self):
        cleaned = super().clean()
        if any(nama in self.errors for nama in AspekLegalitas.ITEM):
            return cleaned
        errors = legalitas.validasi_jawaban(
            self.jawaban(), self.kredensial, lengkap=self.lengkap, tanggal_acuan=self.tanggal_acuan, evaluasi=self.evaluasi
        )
        for nama, pesan in errors.items():
            self.add_error(nama if nama in self.fields else None, pesan)
        return cleaned
