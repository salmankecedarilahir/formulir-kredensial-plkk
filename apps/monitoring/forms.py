from django import forms

from apps.faskes.models import KantorCabang, Wilayah
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.plkb.models import KredensialPLKB

from . import queries


class FormMasuk(forms.Form):
    """Form masuk. Kesalahan sengaja tidak membedakan 'username tidak ada' dari 'sandi salah' dan dari 'tanpa izin'."""

    username = forms.CharField(
        label="Username", max_length=150, strip=True,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autocapitalize": "none", "spellcheck": "false", "autofocus": True}),
    )
    password = forms.CharField(
        label="Password", max_length=256, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}, render_value=False),
    )


class FormFilter(forms.Form):
    """Filter dashboard (GET). Nilai tidak valid diabaikan dan dilaporkan; tidak pernah menjadi kondisi query mentah."""

    q = forms.CharField(label="Cari", required=False, max_length=100, strip=True,
                        widget=forms.TextInput(attrs={"placeholder": "Nama faskes, kode, atau kantor cabang", "type": "search"}))
    wilayah = forms.ChoiceField(label="Wilayah", required=False)
    kantor = forms.ChoiceField(label="Kantor cabang", required=False)
    jenis = forms.ChoiceField(label="Jenis", required=False, choices=[("", "Semua jenis"), *queries.PILIHAN_KATEGORI])
    periode = forms.ChoiceField(label="Periode", required=False)
    status = forms.ChoiceField(label="Status", required=False, choices=[("", "Semua status"), *StatusKredensial.choices])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        wilayah = list(Wilayah.objects.pilihan().order_by("nama").values_list("pk", "nama"))
        self._kantor_wilayah = {}
        kelompok = {nama: [] for _, nama in wilayah}
        nama_wilayah = dict(wilayah)
        for pk, nama, wilayah_id in KantorCabang.objects.filter(wilayah__in=[w[0] for w in wilayah]).order_by("nama").values_list("pk", "nama", "wilayah_id"):
            self._kantor_wilayah[str(pk)] = wilayah_id
            kelompok[nama_wilayah[wilayah_id]].append((str(pk), nama))
        self.fields["wilayah"].choices = [("", "Semua wilayah"), *[(str(pk), nama) for pk, nama in wilayah]]
        self.fields["kantor"].choices = [("", "Semua kantor cabang"), *[(w, daftar) for w, daftar in kelompok.items() if daftar]]
        periode = sorted(
            set(Kredensial.objects.order_by().values_list("periode", flat=True).distinct())
            | set(KredensialPLKB.objects.order_by().values_list("periode", flat=True).distinct()),
            reverse=True,
        )
        self.fields["periode"].choices = [("", "Semua periode"), *[(str(p), str(p)) for p in periode]]

    def clean(self):
        data = super().clean()
        wilayah, kantor = data.get("wilayah"), data.get("kantor")
        if wilayah and kantor and self._kantor_wilayah.get(kantor) != int(wilayah):
            self.add_error("kantor", "Kantor cabang tidak berada pada wilayah yang dipilih.")
        return data

    def nilai_valid(self):
        """Filter yang dipakai untuk query: hanya field yang lolos validasi, dengan tipe yang sudah benar."""
        data = {k: v for k, v in (getattr(self, "cleaned_data", {}) or {}).items() if k not in self.errors}
        return queries.Filter(
            q=data.get("q") or "",
            wilayah=int(data["wilayah"]) if data.get("wilayah") else None,
            kantor=int(data["kantor"]) if data.get("kantor") else None,
            jenis=data.get("jenis") or "",
            periode=int(data["periode"]) if data.get("periode") else None,
            status=data.get("status") or "",
        )


class FormFilterRincian(FormFilter):
    """Filter halaman Kanwil / Kantor Cabang: sama dengan dashboard, tetapi Kanwil dan cabang ditentukan path URL (bukan GET)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        del self.fields["wilayah"], self.fields["kantor"]
        self.fields["q"].widget.attrs["placeholder"] = "Nama faskes / PLKB atau kode faskes"


URUT_SAH = ("jumlah", "nama")


def urut_valid(nilai):
    """Urutan tabel rekap: 'jumlah' (bawaan, terbanyak dulu) atau 'nama'. Nilai lain diabaikan."""
    return nilai if nilai in URUT_SAH else URUT_SAH[0]


class FormKonfirmasiDraft(forms.Form):
    """Konfirmasi eksplisit Hapus Draft / Pulihkan (POST + CSRF). Alasan opsional, hanya untuk log audit."""

    konfirmasi = forms.BooleanField(label="Saya sudah memeriksa data di atas dan yakin.", required=True,
                                    error_messages={"required": "Centang konfirmasi terlebih dahulu."})
    alasan = forms.CharField(label="Alasan (opsional, tercatat di log audit)", required=False, max_length=200, strip=True,
                             widget=forms.TextInput(attrs={"placeholder": "mis. draft ganda / salah pilih faskes", "maxlength": 200}))
