from django import forms

from . import klasifikasi
from .models import JenisFaskes, LogKlasifikasiFaskes


class KlasifikasiFaskesForm(forms.Form):
    """Isian klasifikasi jenis faskes oleh petugas berwenang.

    `jenis_diharapkan` + `log_diharapkan` (tersembunyi) hanya penanda versi data saat halaman dibuka, untuk menolak
    form basi; keduanya BUKAN kontrol keamanan. Identitas petugas tidak pernah diterima dari form (selalu request.user).
    """

    jenis = forms.ChoiceField(label="Jenis faskes", choices=klasifikasi.JENIS_PILIHAN, widget=forms.RadioSelect)
    alasan = forms.CharField(
        label="Alasan perubahan",
        max_length=klasifikasi.ALASAN_MAKS,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Wajib. Jelaskan dasar penetapan jenis faskes.",
    )
    dasar_verifikasi = forms.CharField(
        label="Sumber/dasar verifikasi",
        max_length=LogKlasifikasiFaskes._meta.get_field("dasar_verifikasi").max_length,
        required=False,
        help_text="Opsional. Mis. nomor izin operasional atau dokumen yang diperiksa.",
    )
    jenis_diharapkan = forms.ChoiceField(choices=JenisFaskes.choices, widget=forms.HiddenInput)
    log_diharapkan = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    # Konteks audit (halaman asal), hanya dari daftar nilai tetap; tidak memengaruhi otorisasi.
    # Kosong = halaman Buat Kredensial (bentuk POST lama tetap sah).
    asal = forms.ChoiceField(
        choices=[(a, a) for a in klasifikasi.ASAL_HALAMAN], required=False, initial=klasifikasi.ASAL_BUAT_KREDENSIAL,
        widget=forms.HiddenInput,
    )

    def clean_asal(self):
        return self.cleaned_data["asal"] or klasifikasi.ASAL_BUAT_KREDENSIAL

    def clean_alasan(self):
        alasan = self.cleaned_data["alasan"].strip()
        if not alasan:
            raise forms.ValidationError("Alasan perubahan wajib diisi.")
        return alasan
