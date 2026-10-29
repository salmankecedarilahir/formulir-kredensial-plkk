from django import forms

from apps.faskes.models import KantorCabang, Wilayah
from apps.kredensial.models import PERIODE_KREDENSIAL_BARU, PERIODE_MAX, PERIODE_MIN, validasi_mengandung_angka
from . import katalog
from .validators import nama_bersih, teks_aman


class BuatPLKBForm(forms.Form):
    wilayah = forms.ModelChoiceField(label="Wilayah / Kanwil", queryset=Wilayah.objects.pilihan(), empty_label="-- Pilih wilayah --")
    kantor = forms.ModelChoiceField(label="Kantor Cabang", queryset=KantorCabang.objects.none(),
                                    empty_label="-- Pilih kantor cabang --",
                                    error_messages={"invalid_choice": "Kantor Cabang tidak berada pada Kanwil yang dipilih."})
    nama = forms.CharField(label="Nama PLKB / Faskes", max_length=255, min_length=3,
                           widget=forms.TextInput(attrs={"autocomplete": "organization"}))
    periode = forms.IntegerField(label="Periode (Tahun)", min_value=PERIODE_MIN, max_value=PERIODE_MAX,
                                 widget=forms.NumberInput(attrs={"readonly": True}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._submitted_periode = None
        if self.is_bound:
            self._submitted_periode = self.data.get(self.add_prefix("periode"))
            self.data = self.data.copy()
            self.data[self.add_prefix("periode")] = str(PERIODE_KREDENSIAL_BARU)
        self.fields["periode"].initial = PERIODE_KREDENSIAL_BARU
        raw = self.data.get("wilayah") if self.is_bound else self.initial.get("wilayah")
        try:
            pk = int(raw)
            valid = 0 < pk < 2**63
        except (ValueError, TypeError):
            valid = False
        if valid:
            self.fields["kantor"].queryset = KantorCabang.objects.filter(
                wilayah_id=pk, wilayah__in=Wilayah.objects.pilihan()).order_by("nama")

    def clean_nama(self):
        return nama_bersih(self.cleaned_data["nama"])

    def clean(self):
        data = super().clean()
        if self._submitted_periode not in (None, str(PERIODE_KREDENSIAL_BARU), PERIODE_KREDENSIAL_BARU):
            self.add_error("periode", f"Periode kredensial baru harus {PERIODE_KREDENSIAL_BARU}.")
        if data.get("kantor") and data["kantor"].wilayah_id != getattr(data.get("wilayah"), "pk", None):
            self.add_error("kantor", "Kantor Cabang tidak berada pada Kanwil yang dipilih.")
        return data


class FormulirPLKBForm(forms.Form):
    revisi = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def __init__(self, *args, record, lengkap=False, **kwargs):
        self.record = record
        super().__init__(*args, **kwargs)
        self.fields["nama"] = forms.CharField(label="Nama PLKB", disabled=True, initial=record.nama)
        for item in (*katalog.IDENTITAS, *katalog.PENGESAHAN):
            options = dict(label=item["label"], required=lengkap and item in katalog.IDENTITAS)
            kind = item["tipe"]
            if kind == "email":
                field = forms.EmailField(max_length=254, **options)
            elif kind == "date":
                field = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **options)
            elif kind == "kepemilikan":
                field = forms.ChoiceField(choices=[("", "-- Pilih --"), *[(p, p) for p in katalog.KEPEMILIKAN]], **options)
            else:
                field = forms.CharField(max_length=2000 if kind == "text" else 255,
                    validators=[teks_aman, *([validasi_mengandung_angka] if kind in {"phone", "postal", "number"} else [])],
                    widget=forms.Textarea(attrs={"rows": 3}) if kind == "text" else forms.TextInput, **options)
            self.fields[item["kode"]] = field
        for item in (*katalog.LEGALITAS, *katalog.ITEM_SKOR):
            self.fields[item["kode"]] = forms.ChoiceField(label=item["label"], required=lengkap, widget=forms.RadioSelect,
                choices=[(p["kode"], p["label"]) for p in item["pilihan"]])
        self.bagian = [
            ("Identitas PLKB", [self["nama"], *[self[i["kode"]] for i in katalog.IDENTITAS[:6]]], []),
            ("Identitas Pemilik", [self[i["kode"]] for i in katalog.IDENTITAS[6:]], []),
            ("A. ASPEK LEGALITAS", [], self.kelompok(katalog.LEGALITAS)),
            *[(a["label"], [], self.kelompok(a["items"])) for a in katalog.ASPEK],
            ("Pengesahan", [self[i["kode"]] for i in katalog.PENGESAHAN], []),
        ]

    def kelompok(self, items):
        result = []
        for item in items:
            group = item.get("kelompok", "")
            if not result or result[-1][0] != group:
                result.append((group, []))
            result[-1][1].append(self[item["kode"]])
        return result

    def clean(self):
        data = super().clean()
        if "nama" in self.data and self.data["nama"] != self.record.nama:
            self.add_error("nama", "Nama PLKB mengikuti identitas saat draft dibuat.")
        return data

    def data_simpan(self):
        identity = {}
        for item in (*katalog.IDENTITAS, *katalog.PENGESAHAN):
            value = self.cleaned_data.get(item["kode"]) or ""
            identity[item["kode"]] = value.isoformat() if hasattr(value, "isoformat") else value
        answers = {i["kode"]: self.cleaned_data.get(i["kode"], "") for i in (*katalog.LEGALITAS, *katalog.ITEM_SKOR)}
        return identity, answers
