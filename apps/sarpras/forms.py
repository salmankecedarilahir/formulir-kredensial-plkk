from django import forms

from . import katalog, services
from .models import AspekSarpras

ID_FORM_SARPRAS = "form-sarpras"


class AspekSarprasForm(forms.Form):
    """Satu pilihan (radio) per butir katalog. Tidak memilih = BELUM_DIJAWAB.

    Pilihan setiap field hanya kode pilihan butir itu sendiri, sehingga kode buatan browser,
    kode milik butir lain, atau BELUM_DIJAWAB yang dikirim eksplisit ditolak ("Pilihan tidak
    valid."). Field lain pada POST (mis. nilai/skor, id kredensial) tidak pernah dibaca.

    - Simpan Draft (`lengkap=False`): boleh belum dijawab.
    - Simpan & Lanjutkan (`lengkap=True`): semua butir wajib (services.validasi_jawaban).
    """

    prefix = "sarpras"
    use_required_attribute = False

    def __init__(self, data=None, *, aspek, lengkap=False, **kwargs):
        super().__init__(data, **kwargs)
        self.lengkap = lengkap
        for butir in katalog.SEMUA_BUTIR:
            tersimpan = getattr(aspek, butir.kode)
            self.fields[butir.kode] = forms.ChoiceField(
                label=butir.label,
                choices=[(p.kode, p.label) for p in butir.pilihan],
                required=lengkap,
                initial=None if tersimpan == katalog.BELUM_DIJAWAB else tersimpan,
                widget=forms.RadioSelect,
                error_messages={"required": services.PESAN_WAJIB, "invalid_choice": services.PESAN_PILIHAN_TIDAK_VALID},
            )

    def jawaban(self):
        return {kode: self.cleaned_data.get(kode) or katalog.BELUM_DIJAWAB for kode in AspekSarpras.ITEM}

    def clean(self):
        cleaned = super().clean()
        if any(kode in self.errors for kode in AspekSarpras.ITEM):
            return cleaned
        # Radio tempat parkir hanya boleh mengirim satu nilai, termasuk pada POST buatan.
        if hasattr(self.data, "getlist") and len(self.data.getlist(self.add_prefix("tempat_parkir"))) > 1:
            self.add_error("tempat_parkir", services.PESAN_PILIHAN_TIDAK_VALID)
            return cleaned
        for kode, pesan in services.validasi_jawaban(self.jawaban(), lengkap=self.lengkap).items():
            self.add_error(kode if kode in self.fields else None, pesan)
        return cleaned
