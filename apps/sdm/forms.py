from django import forms

from . import katalog, services
from .models import AspekSDM, JawabanSDM

ID_FORM_SDM = "form-sdm"
ID_FORM_KANDIDAT = "form-kandidat"


class KandidatForm(forms.Form):
    """Nilai kerja satu dokter (edit baris Verifikasi Tahap 1 atau tambah manual).

    Kategori/spesialisasi yang belum lengkap tetap boleh disimpan (dicek saat konfirmasi
    Tahap 1); nilai di luar pilihan ditolak. Spesialisasi diabaikan bila kategori bukan spesialis.
    """

    use_required_attribute = False

    nama = forms.CharField(label="Nama dokter", max_length=200, error_messages={"required": "Nama dokter wajib diisi."})
    kategori = forms.ChoiceField(label="Kategori", choices=katalog.KATEGORI_DOKTER, initial=katalog.BELUM_TERKLASIFIKASI)
    spesialisasi = forms.ChoiceField(
        label="Spesialisasi", choices=[("", "-- pilih spesialisasi --"), *katalog.SPESIALISASI], required=False
    )
    spesialisasi_lainnya = forms.CharField(label="Spesialisasi lain (sebutkan)", max_length=100, required=False)
    status_aktif = forms.BooleanField(label="Aktif", required=False, initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nama, field in self.fields.items():
            field.widget.attrs.setdefault("aria-label", field.label)
        self.fields["kategori"].widget.attrs["class"] = "js-kategori"
        self.fields["spesialisasi"].widget.attrs["class"] = "js-spesialisasi"
        self.fields["spesialisasi_lainnya"].widget.attrs.update(
            {"class": "js-spesialisasi-lainnya", "placeholder": "Sebutkan spesialisasi lain"}
        )

    def clean_nama(self):
        nama = " ".join(self.cleaned_data["nama"].split())
        if sum(ch.isalpha() for ch in nama) < 2:
            raise forms.ValidationError("Nama dokter wajib diisi.")
        return nama

    def clean(self):
        cleaned = super().clean()
        if "kategori" in cleaned:
            kategori, spesialisasi, lainnya = services.normalisasi_klasifikasi(
                cleaned["kategori"], cleaned.get("spesialisasi") or "", cleaned.get("spesialisasi_lainnya") or ""
            )
            cleaned.update(kategori=kategori, spesialisasi=spesialisasi, spesialisasi_lainnya=lainnya)
        return cleaned

    @classmethod
    def untuk_kandidat(cls, kandidat, data=None):
        initial = {
            "nama": kandidat.nama,
            "kategori": kandidat.kategori,
            "spesialisasi": kandidat.spesialisasi,
            "spesialisasi_lainnya": kandidat.spesialisasi_lainnya,
            "status_aktif": kandidat.status_aktif,
        }
        return cls(data, initial=initial, prefix=f"k{kandidat.pk}")


def _pilihan(nama):
    return [(JawabanSDM.YA, services.label_ya(nama)), (JawabanSDM.TIDAK, JawabanSDM.TIDAK.label)]


class AspekSDMForm(forms.Form):
    """Butir manual Aspek SDM (Ada/Ya atau Tidak). Tidak memilih = BELUM_DIJAWAB.

    - Simpan Draft (`lengkap=False`): boleh belum dijawab.
    - Simpan & Lanjutkan (`lengkap=True`): semua butir wajib + syarat daftar dokter final dan aturan
      jumlah dokter umum (lihat services.validasi_jawaban). Form hanya memetakan errornya.
    "Dokter di Ruang gawat darurat" tetap pilihan eksplisit admin; tidak disimpulkan dari daftar dokter.
    """

    prefix = "sdm"
    use_required_attribute = False

    def __init__(self, data=None, *, kredensial, aspek, lengkap=False, **kwargs):
        super().__init__(data, **kwargs)
        self.kredensial = kredensial
        self.aspek = aspek
        self.lengkap = lengkap
        for nama in AspekSDM.ITEM:
            tersimpan = getattr(aspek, nama)
            label_ya = services.label_ya(nama)
            self.fields[nama] = forms.ChoiceField(
                label=AspekSDM.label_item(nama),
                choices=_pilihan(nama),
                required=lengkap,
                initial=None if tersimpan == JawabanSDM.BELUM_DIJAWAB else tersimpan,
                widget=forms.RadioSelect,
                error_messages={"required": f"Pilih {label_ya} atau Tidak.", "invalid_choice": "Pilihan tidak valid."},
            )

    def jawaban(self):
        return {nama: self.cleaned_data.get(nama) or JawabanSDM.BELUM_DIJAWAB for nama in AspekSDM.ITEM}

    def clean(self):
        cleaned = super().clean()
        if any(nama in self.errors for nama in AspekSDM.ITEM):
            return cleaned
        errors = services.validasi_jawaban(self.jawaban(), self.kredensial, lengkap=self.lengkap, aspek=self.aspek)
        for nama, pesan in errors.items():
            self.add_error(nama if nama in self.fields else None, pesan)
        return cleaned
