"""Halaman Aspek Sarana dan Prasarana: /kredensial/<pk>/sarana-prasarana/

Kepemilikan selalu dari URL (kredensial dicari dengan pk di URL; lain -> 404). Nilai
kredensial atau skor pada body POST tidak pernah dibaca; hanya kode jawaban per butir.
Tanpa autentikasi pengguna (aplikasi demo).
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views import View

from apps.accounts.aktor import aktor_untuk
from apps.kredensial.steps import susun_langkah
from apps.kredensial.views import (
    AKSI_LANJUT,
    AKSI_SIMPAN,
    _ambil_kredensial,
    simpan_satu_tombol,
    tolak_bila_formulir_terkunci,
)
from apps.scoring import sarpras as aturan

from . import katalog, services
from .forms import ID_FORM_SARPRAS, AspekSarprasForm
from .models import LogSarpras


def _kelompok_tampilan(form, hasil):
    """Baris per kelompok: field radio dipasangkan dengan pilihan katalog (label + nilai) dan nilai tersimpan."""
    hasil_kelompok = {k.kode: k for k in hasil.kelompok}
    kelompok = []
    for k in katalog.KELOMPOK:
        hk = hasil_kelompok[k.kode]
        nilai_butir = {b.kode: b for b in hk.butir}
        baris = []
        for butir in k.butir:
            field = form[butir.kode]
            baris.append(
                {
                    "butir": butir,
                    "field": field,
                    # urutan subwidget = urutan pilihan katalog (choices dibangun dari katalog)
                    "pilihan": list(zip(field.subwidgets, butir.pilihan)),
                    "nilai": nilai_butir[butir.kode],
                }
            )
        kelompok.append({"kelompok": k, "hasil": hk, "baris": baris})
    return kelompok


def render_sarpras(request, kredensial, *, form=None, status=200):
    aspek = services.aspek_sarpras(kredensial)
    if form is None:
        form = AspekSarprasForm(aspek=aspek)
    hasil = services.evaluasi_sarpras(aspek=aspek)  # dari jawaban TERSIMPAN, dihitung di server
    context = {
        "kredensial": kredensial,
        "aspek": aspek,
        "langkah": susun_langkah(kredensial, aktif="sarana"),
        "form": form,
        "kelompok": _kelompok_tampilan(form, hasil),
        "hasil_nilai": hasil,
        "jumlah_belum_dijawab": len(aspek.belum_dijawab()),
        "jumlah_butir": len(katalog.ITEM),
        "log": list(LogSarpras.objects.filter(kredensial=kredensial).select_related("oleh")[:10]),
        "LABEL_STATUS": aturan.LABEL_STATUS,
        "STATUS_FINAL": aturan.STATUS_FINAL,
        "STATUS_PERLU_KONFIRMASI": aturan.STATUS_PERLU_KONFIRMASI,
        "ID_FORM_SARPRAS": ID_FORM_SARPRAS,
        "AKSI_SIMPAN": AKSI_SIMPAN,
    }
    return render(request, "sarpras/sarpras.html", context, status=status)


class SarprasView(View):
    """Isi Aspek Sarana dan Prasarana.

      - "Simpan Draft"       : boleh belum lengkap; nilai b tidak dicatat.
      - "Simpan & Lanjutkan" : semua butir wajib dijawab; Nilai Aspek (b) dihitung ulang di server dan
                               dicatat; status kredensial tidak berubah; lanjut ke halaman Aspek Lainnya.
    Aksi yang tidak dikenal dianggap Simpan Draft.
    """

    def get(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci
        return render_sarpras(request, kredensial)

    def post(self, request, pk):
        kredensial = _ambil_kredensial(pk)
        terkunci = tolak_bila_formulir_terkunci(request, kredensial)
        if terkunci:
            return terkunci

        aksi = request.POST.get("aksi")
        if aksi == AKSI_SIMPAN:
            halaman = simpan_satu_tombol(
                request,
                lambda lengkap: self._simpan(request, kredensial, lengkap),
                nama="Data Sarana dan Prasarana",
                render_halaman=lambda form: render_sarpras(request, kredensial, form=form),
            )
            if halaman is not None:
                return halaman
            messages.success(request, services.PESAN_SARPRAS_LANJUT)
            return redirect("aspek_lainnya:aspek_lainnya", pk=kredensial.pk)

        lanjut = aksi == AKSI_LANJUT
        form = self._simpan(request, kredensial, lanjut)
        if form.errors:
            messages.error(
                request,
                "Data Sarana dan Prasarana belum disimpan. Jawab semua butir dan periksa pesan yang bertanda salah."
                if lanjut
                else "Draft Sarana dan Prasarana belum disimpan. Periksa pesan yang bertanda salah.",
            )
            return render_sarpras(request, kredensial, form=form)

        if lanjut:
            messages.success(request, services.PESAN_SARPRAS_LANJUT)
            return redirect("aspek_lainnya:aspek_lainnya", pk=kredensial.pk)
        messages.success(request, "Draft Sarana dan Prasarana berhasil disimpan.")
        return redirect("sarpras:sarpras", pk=kredensial.pk)

    def _simpan(self, request, kredensial, lengkap):
        """Validasi lalu simpan jawaban bila valid. Tersimpan bila form tanpa error."""
        aspek = services.aspek_sarpras(kredensial)
        form = AspekSarprasForm(request.POST, aspek=aspek, lengkap=lengkap)
        if form.is_valid():
            try:
                services.simpan_aspek_sarpras(kredensial, form.jawaban(), oleh=aktor_untuk(request), lengkap=lengkap)
            except services.SarprasTidakValid as exc:  # lapis kedua: aturan dicek ulang di service
                for kode, pesan in exc.errors.items():
                    form.add_error(kode if kode in form.fields else None, pesan)
            except services.SarprasError as exc:
                form.add_error(None, str(exc))
        return form
