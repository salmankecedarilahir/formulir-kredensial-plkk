import re

from django import forms

from apps.documents.forms import FORMAT_TANGGAL_INPUT

from . import katalog, rekap, services
from .models import AspekSDM, JawabanSDM

ID_FORM_SDM = "form-sdm"
ID_FORM_KANDIDAT = "form-kandidat"
ID_FORM_REKAP = "form-rekap"
JUMLAH_BARIS_BARU = 3


class BarisRekapForm(forms.Form):
    """Satu baris tabel Rekap SIP Dokter (koreksi admin). Baris baru yang dibiarkan kosong diabaikan."""

    use_required_attribute = False

    nama = forms.CharField(label="Nama dokter", max_length=200, required=False)
    jenis = forms.ChoiceField(label="Jenis dokter", choices=rekap.PILIHAN_JENIS, required=False)
    spesialisasi_lainnya = forms.CharField(label="Spesialisasi lain", max_length=100, required=False)
    nomor_sip = forms.CharField(label="Nomor SIP", max_length=150, required=False)
    berlaku_sampai = forms.DateField(
        label="Berlaku sampai",
        required=False,
        input_formats=FORMAT_TANGGAL_INPUT,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    hapus = forms.BooleanField(label="Hapus", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("aria-label", field.label)
        self.fields["jenis"].widget.attrs["class"] = "js-jenis-dokter"
        self.fields["spesialisasi_lainnya"].widget.attrs.update(
            {"class": "js-spesialisasi-lainnya", "placeholder": "Sebutkan spesialisasi"}
        )

    @classmethod
    def untuk_baris(cls, baris, data=None):
        initial = {
            "nama": baris.nama,
            "jenis": rekap.nilai_jenis(baris),
            "spesialisasi_lainnya": baris.spesialisasi_lainnya,
            "nomor_sip": baris.nomor_sip,
            "berlaku_sampai": baris.berlaku_sampai,
        }
        return cls(data, initial=initial, prefix=f"r{baris.pk}")

    def data_baris(self):
        kategori, spesialisasi, lainnya = rekap.klasifikasi_dari_jenis(
            self.cleaned_data.get("jenis") or "", self.cleaned_data.get("spesialisasi_lainnya") or ""
        )
        return {
            "nama": " ".join((self.cleaned_data.get("nama") or "").split())[:200],
            "nomor_sip": (self.cleaned_data.get("nomor_sip") or "").strip()[:150],
            "berlaku_sampai": self.cleaned_data.get("berlaku_sampai"),
            "kategori": kategori,
            "spesialisasi": spesialisasi,
            "spesialisasi_lainnya": lainnya,
        }

    def kosong(self):
        data = self.cleaned_data
        return not (data.get("nama") or data.get("nomor_sip") or data.get("berlaku_sampai") or data.get("jenis"))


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


POLA_JUMLAH = re.compile(r"[0-9]+")
POLA_JUMLAH_NEGATIF = re.compile(r"-[0-9]+")
PESAN_JUMLAH_INVALID = "Masukkan bilangan bulat, tanpa huruf, titik, atau koma."
PESAN_JUMLAH_NEGATIF = "Jumlah tidak boleh negatif."
PESAN_JUMLAH_TERLALU_BESAR = "Angka terlalu besar untuk disimpan."


def _batas_teknis(nilai):
    # Batas TEKNIS kolom BigInt, bukan batas bisnis: jumlah dokter tidak dibatasi di atas ini.
    if nilai > services.JUMLAH_BATAS_TEKNIS:
        raise forms.ValidationError(PESAN_JUMLAH_TERLALU_BESAR, code="terlalu_besar")


class JumlahField(forms.IntegerField):
    """Jumlah dokter: bilangan bulat >= 0, TANPA batas atas (tidak ada atribut max di HTML maupun validasi bisnis).

    Lebih ketat dari IntegerField bawaan: "1.000", "1,5", "5.0", "1e3", dan spasi di tengah ditolak (bawaan Django
    diam-diam membaca "1.000" sebagai 1). Kosong = belum diisi (None).
    """

    default_error_messages = {"invalid": PESAN_JUMLAH_INVALID, "min_value": PESAN_JUMLAH_NEGATIF}

    def __init__(self, **kwargs):
        kwargs.setdefault("validators", [_batas_teknis])
        super().__init__(
            min_value=0,
            widget=forms.NumberInput(
                attrs={"inputmode": "numeric", "pattern": "[0-9]*", "step": "1", "autocomplete": "off", "placeholder": "0"}
            ),
            **kwargs,
        )

    def to_python(self, value):
        if value in self.empty_values:
            return None
        teks = str(value).strip()
        if POLA_JUMLAH_NEGATIF.fullmatch(teks):
            raise forms.ValidationError(self.error_messages["min_value"], code="min_value")
        if not POLA_JUMLAH.fullmatch(teks):
            raise forms.ValidationError(self.error_messages["invalid"], code="invalid")
        return int(teks)


class AspekSDMJumlahForm(AspekSDMForm):
    """Alur input jumlah (credential baru): jumlah dokter umum + 17 spesialis, ditambah butir Ya/Tidak.

    - Simpan Draft (`lengkap=False`): jumlah boleh kosong; yang diisi tetap harus bilangan bulat >= 0.
    - Simpan & Lanjutkan (`lengkap=True`): semua jumlah wajib diisi (0 = tidak ada), semua butir Ya/Tidak
      dijawab, Rekap SIP Dokter sudah diunggah, dan jumlah dokter umum memiliki aturan nilai.
    Tidak ada batas maksimum jumlah.
    """

    def __init__(self, data=None, *, kredensial, aspek, lengkap=False, **kwargs):
        super().__init__(data, kredensial=kredensial, aspek=aspek, lengkap=lengkap, **kwargs)
        pesan_kosong = {"required": services.PESAN_JUMLAH_KOSONG}
        self.fields[katalog.FIELD_JUMLAH_DOKTER_UMUM] = JumlahField(
            label="Jumlah dokter umum",
            required=lengkap,
            initial=getattr(aspek, katalog.FIELD_JUMLAH_DOKTER_UMUM),
            error_messages=pesan_kosong,
        )
        for kode, label in katalog.SPESIALISASI_RESMI:
            nama = katalog.FIELD_JUMLAH_SPESIALIS[kode]
            self.fields[nama] = JumlahField(label=label, required=lengkap, initial=getattr(aspek, nama), error_messages=pesan_kosong)
        for nama, field in self.fields.items():
            if nama in katalog.FIELD_JUMLAH:
                field.widget.attrs["aria-label"] = f"Jumlah {field.label}"

    def jumlah(self):
        return {nama: self.cleaned_data.get(nama) for nama in katalog.FIELD_JUMLAH}

    def clean(self):
        cleaned = forms.Form.clean(self)  # sengaja melewati clean() alur lama (daftar dokter FINAL)
        if any(nama in self.errors for nama in (*AspekSDM.ITEM, *katalog.FIELD_JUMLAH)):
            return cleaned
        errors = services.validasi_jawaban(
            self.jawaban(), self.kredensial, lengkap=self.lengkap, aspek=self.aspek, jumlah=self.jumlah()
        )
        for nama, pesan in errors.items():
            self.add_error(nama if nama in self.fields else None, pesan)
        return cleaned
