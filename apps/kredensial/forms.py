from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.faskes.models import Faskes, Wilayah, nama_faskes_ganda

from .models import (
    PERIODE_MAX,
    PERIODE_MIN,
    IdentitasPemilik,
    IdentitasPLKK,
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
