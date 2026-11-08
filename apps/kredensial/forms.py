from django import forms
from django.core.exceptions import ValidationError
from django.forms.models import ModelChoiceIterator
from django.urls import reverse

from apps.faskes import faskes_baru, klasifikasi
from apps.faskes.models import Faskes, KantorCabang, Wilayah, nama_faskes_ganda

from . import legalitas
from .models import (
    PERIODE_KREDENSIAL_BARU,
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


class _FaskesChoiceIterator(ModelChoiceIterator):
    """Opsi "+ Faskes Baru / Tidak Ada di Daftar" tepat setelah opsi kosong, bila fitur faskes baru aktif."""

    def __iter__(self):
        opsi = super().__iter__()
        if self.field.empty_label is not None:
            yield next(opsi)
        if self.field.izinkan_faskes_baru:
            yield (faskes_baru.NILAI_PILIHAN, faskes_baru.LABEL_PILIHAN)
        yield from opsi

    def __len__(self):
        return super().__len__() + (1 if self.field.izinkan_faskes_baru else 0)


class FaskesChoiceField(forms.ModelChoiceField):
    """Faskes master, atau (bila `izinkan_faskes_baru`) nilai khusus faskes_baru.NILAI_PILIHAN yang dikembalikan apa adanya."""

    iterator = _FaskesChoiceIterator
    nama_ganda = frozenset()
    izinkan_faskes_baru = False

    def to_python(self, value):
        if self.izinkan_faskes_baru and value == faskes_baru.NILAI_PILIHAN:
            return faskes_baru.NILAI_PILIHAN
        return super().to_python(value)

    def label_from_instance(self, obj):
        return obj.label_pilihan(self.nama_ganda)


class FaskesSelect(forms.Select):
    """Select faskes yang menyertakan kode faskes pada atribut data-kode tiap opsi.

    Saklar klasifikasi hidup: juga jenis faskes (data-jenis-label, data-terverifikasi, data-keterangan), formulir hasil
    routing (data-formulir, data-bisa-dibuat) dan, hanya bila `boleh_klasifikasi`, data-url-klasifikasi; sama dengan isi API
    dropdown (halaman dikirim ulang karena galat validasi).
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
                option["attrs"]["data-formulir"] = info["formulir"]
                option["attrs"]["data-bisa-dibuat"] = "1" if info["bisa_dibuat"] else "0"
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

    Pilihan Wilayah / Kanwil tidak memuat wilayah demo fiktif (`Wilayah.objects.pilihan()`), juga untuk POST manual.

    FASKES_BARU_AKTIF hidup: nilai faskes "baru" (ALUR B, tombol "+ Faskes Baru / Tidak Ada di Daftar") membuka nama,
    jenis faskes, dan jenis formulir. Ketiganya HANYA dibaca pada ALUR B; pada faskes master nilainya diabaikan (formulir
    tetap dari routing). Kombinasi jenis/formulir tidak lazim dan nama yang mirip faskes lain wajib dikonfirmasi
    (`peringatan`). Pada ALUR B kode faskes TIDAK diminta dan `kode_faskes` yang terkirim diabaikan: faskes baru belum
    punya kode; entri baru diberi kode sementara oleh services.buat_kredensial_faskes_baru.
    """

    wilayah = forms.ModelChoiceField(
        label="Wilayah / Kanwil",
        queryset=Wilayah.objects.pilihan(),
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
        widget=forms.NumberInput(attrs={"readonly": True}),
    )

    # ALUR B (faskes baru). Pilihan memakai CharField + RadioSelect: nilainya divalidasi di clean HANYA pada ALUR B,
    # sehingga isian ini tidak pernah memengaruhi (atau menggagalkan) pembuatan kredensial faskes master.
    nama_faskes_baru = forms.CharField(
        label="Nama Faskes Baru",
        required=False,
        widget=forms.TextInput(attrs={"maxlength": faskes_baru.NAMA_MAKS, "autocomplete": "off"}),
    )
    jenis_faskes_baru = forms.CharField(
        label="Jenis Faskes", required=False, widget=forms.RadioSelect(choices=faskes_baru.JENIS_PILIHAN)
    )
    formulir_faskes_baru = forms.CharField(
        label="Jenis Formulir Kredensial", required=False, widget=forms.RadioSelect(choices=faskes_baru.FORMULIR_PILIHAN)
    )
    konfirmasi_peringatan = forms.BooleanField(
        label="Saya sudah memeriksa peringatan di atas dan tetap ingin membuat draft dengan pilihan ini.", required=False
    )
    kode_peringatan = forms.CharField(required=False, widget=forms.HiddenInput)

    # Diisi bila faskes + periode sudah memiliki kredensial (untuk tautan di template).
    kredensial_ada = None

    def __init__(self, *args, boleh_klasifikasi=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._submitted_periode = None
        if self.is_bound:
            self._submitted_periode = self.data.get(self.add_prefix("periode"))
            self.data = self.data.copy()
            self.data[self.add_prefix("periode")] = str(PERIODE_KREDENSIAL_BARU)
        self.fields["faskes"].widget.boleh_klasifikasi = boleh_klasifikasi
        self.fields["faskes"].izinkan_faskes_baru = faskes_baru.fitur_aktif()
        self.fields["periode"].initial = PERIODE_KREDENSIAL_BARU
        if not faskes_baru.pratama_tersedia():
            self.fields["formulir_faskes_baru"].widget = JawabanRadioSelect(
                choices=faskes_baru.FORMULIR_PILIHAN, opsi_nonaktif={klasifikasi.FORMULIR_PRATAMA}
            )
        # ALUR B: peringatan yang wajib dikonfirmasi + penanda isinya (lihat _clean_faskes_baru).
        self.peringatan = []
        self.kode_peringatan_baru = ""
        self.entri_faskes_baru = None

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
        ids = list(Wilayah.objects.pilihan().values_list("pk", flat=True)[:2])
        return ids[0] if len(ids) == 1 else None

    def clean(self):
        cleaned = super().clean()
        wilayah, kantor = cleaned.get("wilayah"), cleaned.get("kantor")
        faskes, periode = cleaned.get("faskes"), cleaned.get("periode")

        if self._submitted_periode not in (None, str(PERIODE_KREDENSIAL_BARU), PERIODE_KREDENSIAL_BARU):
            self.add_error("periode", f"Periode kredensial baru harus {PERIODE_KREDENSIAL_BARU}.")

        # Pertahanan berlapis (queryset sudah membatasi): rantai master harus konsisten.
        if kantor and wilayah and kantor.wilayah_id != wilayah.pk:
            self.add_error("kantor", "Kantor cabang tidak ditemukan pada wilayah yang dipilih.")
            return cleaned
        if faskes == faskes_baru.NILAI_PILIHAN:
            return self._clean_faskes_baru(cleaned)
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

    @property
    def alur_faskes_baru(self):
        """Opsi faskes baru sedang dipilih (untuk menampilkan isian ALUR B saat halaman dikirim ulang)."""
        return self.fields["faskes"].izinkan_faskes_baru and self["faskes"].value() == faskes_baru.NILAI_PILIHAN

    def _clean_faskes_baru(self, cleaned):
        """ALUR B. Nama dirapikan; jenis dan formulir wajib dan harus dari daftar; Formulir Pratama hanya bila tersedia.
        Kode faskes tidak dibaca (tidak ada isian kode untuk faskes baru); nilai yang tetap terkirim diabaikan.

        Faskes baru + periode yang sudah memiliki kredensial ditolak (tautan ke yang ada). Kombinasi tidak lazim dan nama
        yang mirip faskes lain pada Kanwil yang sama hanya lolos bila dikonfirmasi untuk PERINGATAN YANG SAMA
        (`kode_peringatan`); peringatan yang berubah (nama/jenis/formulir/kantor diganti) wajib dikonfirmasi ulang.
        Aturan nama/jenis/formulir diperiksa sekali lagi oleh services.buat_kredensial_faskes_baru.
        """
        wilayah, kantor, periode = cleaned.get("wilayah"), cleaned.get("kantor"), cleaned.get("periode")
        nama = faskes_baru.rapikan_nama(cleaned.get("nama_faskes_baru"))
        jenis, formulir = cleaned.get("jenis_faskes_baru") or "", cleaned.get("formulir_faskes_baru") or ""
        cleaned["nama_faskes_baru"], cleaned["kode_faskes"] = nama, ""
        self.errors.pop("kode_faskes", None)  # kode tidak dipakai pada ALUR B: galat bawaan (mis. max_length) tidak relevan
        galat = faskes_baru.galat_pilihan(jenis, formulir)
        pesan_nama = faskes_baru.galat_nama(nama)
        if pesan_nama:
            galat["nama_faskes_baru"] = pesan_nama
        for field, pesan in galat.items():
            self.add_error(field, pesan)
        if galat or not (wilayah and kantor and periode):
            return cleaned

        entri = faskes_baru.entri_untuk(kantor, nama)
        self.entri_faskes_baru = entri
        if entri is not None:
            ada = Kredensial.objects.filter(faskes=entri, periode=periode).order_by("-versi").first()
            if ada is not None:
                self.kredensial_ada = ada
                raise ValidationError(
                    f"Kredensial untuk faskes baru ini pada periode {periode} sudah ada (versi {ada.versi}). "
                    "Pembuatan revisi belum tersedia pada tahap ini.",
                    code="sudah_ada",
                )

        peringatan = []
        if faskes_baru.kombinasi_tidak_lazim(jenis, formulir):
            peringatan.append(faskes_baru.pesan_kombinasi(jenis, formulir))
        mirip = faskes_baru.faskes_mirip(nama, wilayah=wilayah, kecuali_pk=getattr(entri, "pk", None))
        peringatan += [faskes_baru.pesan_mirip(f) for f in mirip]
        if not peringatan:
            return cleaned
        kode = faskes_baru.kode_konfirmasi(
            kantor_id=kantor.pk, nama=nama, jenis=jenis, formulir=formulir, mirip_pk=[f.pk for f in mirip]
        )
        dikonfirmasi = cleaned.get("konfirmasi_peringatan")
        if dikonfirmasi and cleaned.get("kode_peringatan") == kode:
            return cleaned
        self.peringatan, self.kode_peringatan_baru = peringatan, kode
        self.add_error(
            "konfirmasi_peringatan",
            "Peringatan berubah sejak dikonfirmasi. Periksa kembali, lalu centang konfirmasi."
            if dikonfirmasi
            else "Periksa peringatan di atas, lalu centang konfirmasi untuk tetap membuat draft.",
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

    @property
    def field_identitas(self):
        return [field for field in self if field.name not in IdentitasPLKK.FIELD_PENGESAHAN]

    @property
    def field_pengesahan(self):
        return [self[name] for name in IdentitasPLKK.FIELD_PENGESAHAN]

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
            *IdentitasPLKK.FIELD_PENGESAHAN,
        ]
        widgets = {
            "tanggal_penilaian": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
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
