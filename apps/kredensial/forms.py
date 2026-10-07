from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.faskes.models import Faskes, Wilayah, nama_faskes_ganda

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
    """Select faskes yang menyertakan kode faskes pada atribut data-kode tiap opsi."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        instance = getattr(value, "instance", None)
        if instance is not None:
            option["attrs"]["data-kode"] = instance.kode_faskes
        return option


class KredensialBaruForm(forms.Form):
    """Langkah awal kredensial: pilih wilayah, faskes, dan periode.

    Kode faskes sengaja tidak menjadi field form: nilainya selalu diambil dari
    master faskes yang dipilih sehingga tidak dapat diisi/diubah manual.
    Hanya faskes yang eligible untuk Kredensial PLKK Rumah Sakit yang dapat dipilih.
    """

    wilayah = forms.ModelChoiceField(
        label="Wilayah",
        queryset=Wilayah.objects.all(),
        empty_label="-- Pilih wilayah --",
    )
    faskes = FaskesChoiceField(
        label="Nama Faskes",
        queryset=Faskes.objects.none(),
        empty_label="-- Pilih faskes --",
        widget=FaskesSelect,
        error_messages={
            "invalid_choice": "Faskes tidak ditemukan pada wilayah yang dipilih, atau ditandai bukan rumah sakit."
        },
    )
    periode = forms.IntegerField(
        label="Periode (Tahun)",
        min_value=PERIODE_MIN,
        max_value=PERIODE_MAX,
    )

    # Diisi bila faskes + periode sudah memiliki kredensial (untuk tautan di template).
    kredensial_ada = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["periode"].initial = timezone.localdate().year

        if self.is_bound:
            wilayah_id = self.data.get(self.add_prefix("wilayah"))
        else:
            wilayah_id = self.initial.get("wilayah") or self._satu_satunya_wilayah()
            self.fields["wilayah"].initial = wilayah_id

        # Faskes yang boleh dipilih hanya yang berada di wilayah terpilih dan eligible;
        # selain itu otomatis ditolak sebagai pilihan tidak valid.
        if wilayah_id and str(wilayah_id).isdecimal():
            di_wilayah = Faskes.objects.filter(wilayah_id=int(wilayah_id))
            self.fields["faskes"].queryset = di_wilayah.eligible_kredensial_rs().order_by("nama_faskes", "kode_faskes")
            # Duplikat nama dihitung dari seluruh master wilayah agar label tidak
            # berubah-ubah hanya karena klasifikasi faskes lain.
            self.fields["faskes"].nama_ganda = nama_faskes_ganda(di_wilayah)

    @staticmethod
    def _satu_satunya_wilayah():
        ids = list(Wilayah.objects.values_list("pk", flat=True)[:2])
        return ids[0] if len(ids) == 1 else None

    def clean(self):
        cleaned = super().clean()
        faskes, periode = cleaned.get("faskes"), cleaned.get("periode")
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
