from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from apps.accounts import cakupan as cakupan_cabang
from apps.accounts.aktor import aktor_untuk
from apps.faskes.models import KantorCabang, Wilayah
from apps.kredensial import pemilik
from apps.kredensial.models import PERIODE_KREDENSIAL_BARU
from . import katalog
from .forms import FormulirPLKBForm
from .models import KredensialPLKB
from .scoring import hitung
from .validators import kunci_nama


class NomorPengajuanBentrok(Exception):
    """Nomor pengajuan bentrok berulang kali karena pengiriman bersamaan; tidak ada data yang dibuat."""


PERCOBAAN_NOMOR_PENGAJUAN = 5


def nomor_pengajuan_berikutnya(key):
    """Nomor pengajuan berikutnya untuk Kantor Cabang + nama (dinormalisasi) + periode: terbesar + 1 (1 bila belum ada)."""
    from django.db.models import Max

    return (KredensialPLKB.objects.filter(**key).aggregate(m=Max("nomor_pengajuan"))["m"] or 0) + 1


def aktif():
    return bool(settings.PLKB_AKTIF)


def terlihat(request):
    qs = KredensialPLKB.objects.all()
    if cakupan_cabang.fitur_aktif():  # RBAC Kanwil/KC (login SSO): hanya cakupan penugasan; tanpa penugasan: kosong
        c = cakupan_cabang.untuk_request(request)
        return c.saring_plkb(qs) if c else qs.none()
    return pemilik.milik(qs, request) if pemilik.fitur_aktif() else qs


def dashboard(request):
    from django.core.paginator import Paginator
    from django.db.models import Count, Q

    from apps.monitoring.draft import plkb_aktif

    qs = plkb_aktif(terlihat(request))  # draft yang dihapus dari dashboard monitoring tidak tampil/dihitung sampai dipulihkan
    counts = qs.aggregate(
        DRAFT=Count("pk", filter=Q(revisi=0, selesai=False)),
        IN_PROGRESS=Count("pk", filter=Q(revisi__gt=0, selesai=False)),
        READY_FOR_EXPORT=Count("pk", filter=Q(selesai=True)),
    )
    return Paginator(qs, 25).get_page(request.GET.get("plkb_page")), counts


@transaction.atomic
def buat(*, data, request):
    if not aktif():
        raise PermissionDenied("Pembuatan PLKB tidak aktif.")
    if data.get("periode") != PERIODE_KREDENSIAL_BARU:
        raise ValidationError({"periode": f"Periode kredensial baru harus {PERIODE_KREDENSIAL_BARU}."})
    # Lock the existing office; never insert into Wilayah, KantorCabang, Faskes or Kredensial.
    cakupan_cabang.pastikan_boleh_tulis_kantor(request, data["kantor"].pk)  # RBAC: hanya kantor KC pengguna
    kantor = KantorCabang.objects.select_for_update().get(
        pk=data["kantor"].pk, wilayah=data["wilayah"], wilayah__in=Wilayah.objects.pilihan())
    # Kantor + nama + periode yang sudah memiliki pengajuan TIDAK ditolak: pengajuan baru (kosong, ber-ID sendiri, milik
    # browser pembuatnya) mendapat nomor berikutnya. Pengajuan lain tidak dibaca isinya maupun diubah. Kunci Kantor
    # Cabang di atas menyerialkan pembuatan bersamaan; constraint unik (+ nomor) adalah pengaman terakhir.
    key = dict(kantor=kantor, nama_kunci=kunci_nama(data["nama"]), periode=data["periode"])
    pemilik_baru = pemilik.pastikan_pemilik(request) if pemilik.fitur_aktif() else None
    for _ in range(PERCOBAAN_NOMOR_PENGAJUAN):
        record = KredensialPLKB(wilayah=data["wilayah"], kantor=kantor, nama=data["nama"],
                                nama_kunci=key["nama_kunci"], periode=data["periode"],
                                nomor_pengajuan=nomor_pengajuan_berikutnya(key),
                                wilayah_snapshot=data["wilayah"].nama, kantor_snapshot=kantor.nama,
                                dibuat_oleh=aktor_untuk(request), pemilik_browser=pemilik_baru)
        record.full_clean(validate_unique=False, validate_constraints=False)
        try:
            with transaction.atomic():
                record.save()
            return record
        except IntegrityError:
            if not KredensialPLKB.objects.filter(**key, nomor_pengajuan=record.nomor_pengajuan).exists():
                raise
    raise NomorPengajuanBentrok


@transaction.atomic
def simpan(*, pk, data, request, lengkap):
    if not aktif():
        raise PermissionDenied("Pengisian PLKB tidak aktif.")
    record = terlihat(request).select_for_update().get(pk=pk)
    from apps.monitoring.draft import pastikan_plkb_belum_dihapus

    pastikan_plkb_belum_dihapus(record)  # setelah baris terkunci: Hapus Draft yang menang lebih dulu selalu terlihat
    if record.versi_katalog != katalog.VERSI:
        raise ValidationError("Versi katalog PLKB berbeda.")
    form = FormulirPLKBForm(data, record=record, lengkap=lengkap)
    if not form.is_valid():
        return record, form, False, False
    if form.cleaned_data["revisi"] != record.revisi:
        form.add_error(None, "Data telah disimpan pada tab lain. Muat ulang sebelum mengubah jawaban.")
        return record, form, False, True
    record.identitas, record.jawaban = form.data_simpan()
    record.selesai = lengkap
    record.revisi += 1
    record.disimpan_oleh = aktor_untuk(request)
    record.full_clean()
    record.save(update_fields=["identitas", "jawaban", "selesai", "revisi", "disimpan_oleh", "updated_at"])
    return record, form, True, False


def hasil(record):
    if record.versi_katalog != katalog.VERSI:
        raise ValidationError("Versi katalog PLKB berbeda; hasil tidak dinilai ulang otomatis.")
    sections = []
    for title, items in [("A. ASPEK LEGALITAS", katalog.LEGALITAS), *[(a["label"], a["items"]) for a in katalog.ASPEK]]:
        rows = []
        for item in items:
            option = next((p for p in item["pilihan"] if p["kode"] == record.jawaban.get(item["kode"])), None)
            rows.append(dict(label=item["label"], kelompok=item.get("kelompok", ""), cell=item["cell"],
                             jawaban=option["label"] if option else "Belum dijawab", skor=option.get("skor") if option else None))
        sections.append((title, rows))
    return dict(record=record, hasil=hitung(record.jawaban), bagian=sections,
                identitas=[(i["label"], record.identitas.get(i["kode"], "")) for i in katalog.IDENTITAS[:6]],
                pemilik=[(i["label"], record.identitas.get(i["kode"], "")) for i in katalog.IDENTITAS[6:]],
                pengesahan=[(i["label"], record.identitas.get(i["kode"], "")) for i in katalog.PENGESAHAN],
                bisa_edit=aktif(), versi_katalog=record.versi_katalog)
