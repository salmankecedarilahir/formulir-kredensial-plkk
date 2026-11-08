from django import forms
from apps.kredensial.forms import JawabanRadioSelect
from . import dokumen, katalog

# Isian formulir memakai atribut form= ke form utama, sehingga form upload/konfirmasi dokumen dan tabel Rekap SIP
# Dokter dapat diletakkan di antara butir tanpa form bersarang.
ID_FORM = "form-pratama"


def label_jawaban(pilihan):
    """Label pilihan untuk formulir isian (tanpa skor). Pilihan tanpa label di workbook (C91) tidak diberi label karangan."""
    return pilihan["label"] or "(tanpa label pada formulir sumber)"


class FormulirPratamaForm(forms.Form):
    """Draft boleh parsial; lengkap adalah kebijakan aplikasi, bukan validasi Excel.

    Jawaban Ya legalitas Izin Operasional, SIP, NPWP, dan BPJS Ketenagakerjaan wajib didukung dokumen saat lengkap
    (apps/pratama/dokumen.py); Ya yang dilarang (dokumen terverifikasi kedaluwarsa) ditolak juga pada draft.
    """
    revisi = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def __init__(self, *args, kredensial, lengkap=False, evaluasi=None, **kwargs):
        self.kredensial = kredensial
        self.lengkap = lengkap
        self.evaluasi = evaluasi if evaluasi is not None else dokumen.evaluasi(kredensial)
        super().__init__(*args, **kwargs)
        self.fields["nama"] = forms.CharField(label="1. Nama", disabled=True,
                                               initial=kredensial.nama_faskes_snapshot)
        pilihan_jenis = list(katalog.JENIS.items())
        if kredensial.jenis_faskes_snapshot not in katalog.JENIS:  # faskes baru berjenis Rumah Sakit (dikonfirmasi)
            pilihan_jenis.append((kredensial.jenis_faskes_snapshot,
                                  "Rumah sakit (faskes baru; tidak ada pada pilihan formulir Pratama)"))
        self.fields["jenis"] = forms.ChoiceField(label="7. Jenis", disabled=True,
            choices=pilihan_jenis, initial=kredensial.jenis_faskes_snapshot)
        for item in (*katalog.IDENTITAS, *katalog.PENGESAHAN):
            options = dict(label=item["label"], required=lengkap and item in katalog.IDENTITAS)
            tipe = item["tipe"]
            if tipe == "email":
                field = forms.EmailField(max_length=254, **options)
            elif tipe == "date":
                field = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **options)
            elif tipe == "kepemilikan":
                field = forms.ChoiceField(choices=[("", "— Pilih —")] + [(p, p) for p in katalog.SUMBER["kepemilikan"]], **options)
            else:
                field = forms.CharField(max_length=2000 if tipe == "text" else 255,
                    widget=forms.Textarea(attrs={"rows": 3}) if tipe == "text" else forms.TextInput, **options)
            self.fields[item["kode"]] = field
        # Seperti formulir RS: satu radio per butir, hanya label jawaban. Skor/bobot tidak pernah ditampilkan saat
        # mengisi; nilai yang dikirim tetap kode pilihan katalog dan skor dihitung di server (scoring.hitung).
        for item in (*katalog.LEGALITAS, *katalog.ITEM_SKOR):
            hasil = self.evaluasi.get(item["kode"])
            self.fields[item["kode"]] = forms.ChoiceField(label=item["label"], required=lengkap,
                choices=[(p["kode"], label_jawaban(p)) for p in item["pilihan"]],
                widget=JawabanRadioSelect(opsi_nonaktif={dokumen.YA} if hasil and hasil.ya_dilarang else ()))
        for field in self.fields.values():
            field.widget.attrs["form"] = ID_FORM
        # (judul, field, kelompok butir, kunci bagian); kunci dipakai template untuk dokumen legalitas dan Rekap SIP.
        self.bagian = [
            ("Identitas PLKK", [self["nama"], *[self[i["kode"]] for i in katalog.IDENTITAS[:5]],
                                 self["jenis"], *[self[i["kode"]] for i in katalog.IDENTITAS[5:8]]], None, "identitas"),
            ("Identitas Pemilik", [self[i["kode"]] for i in katalog.IDENTITAS[8:]], None, "pemilik"),
            ("A. Aspek Legalitas", None, self._kelompok(katalog.LEGALITAS), "legalitas"),
            *[(a["label"], None, self._kelompok(a["items"]), a["kode"]) for a in katalog.ASPEK],
            ("Pengesahan", [self[i["kode"]] for i in katalog.PENGESAHAN], None, "pengesahan"),
        ]

    def _kelompok(self, items):
        """[(kelompok, [(nomor, field), ...]), ...] urut sesuai worksheet; nomor berurutan per bagian."""
        hasil = []
        for nomor, item in enumerate(items, 1):
            kelompok = item.get("kelompok", "")
            if not hasil or hasil[-1][0] != kelompok:
                hasil.append((kelompok, []))
            hasil[-1][1].append((nomor, self[item["kode"]]))
        return hasil

    def clean(self):
        data = super().clean()
        for key, expected in (("jenis", self.kredensial.jenis_faskes_snapshot),
                              ("nama", self.kredensial.nama_faskes_snapshot)):
            if key in self.data and self.data.get(key) != expected:
                self.add_error(key, "Identitas ini mengikuti master terverifikasi; koreksi melalui petugas berwenang.")
        for kode, pesan in dokumen.masalah(data, self.evaluasi, lengkap=self.lengkap).items():
            if kode not in self.errors:
                self.add_error(kode, pesan)
        return data

    def data_simpan(self):
        identitas = {}
        for i in (*katalog.IDENTITAS, *katalog.PENGESAHAN):
            v = self.cleaned_data.get(i["kode"]) or ""
            identitas[i["kode"]] = v.isoformat() if hasattr(v, "isoformat") else v
        jawaban = {i["kode"]: self.cleaned_data.get(i["kode"], "") for i in (*katalog.LEGALITAS, *katalog.ITEM_SKOR)}
        return identitas, jawaban
