"""Private browser export: a short inventory, bounded JSON and one authenticated stream at a time."""

import re
import uuid
from contextlib import ExitStack
from datetime import timedelta
from functools import wraps
from importlib import import_module
from math import ceil
from time import monotonic
from types import SimpleNamespace
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.contrib.auth import get_user
from django.contrib.auth.models import Permission
from django.core.exceptions import SuspiciousFileOperation
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

from apps.documents.streaming import TIMEOUT, buka_stream, cek_stream
from apps.faskes.models import Wilayah

from . import batas_global, draft, ekspor_data, kuota_ekspor, queries
from .akses import halaman_monitoring, monitoring_wajib, punya_izin, sesi_kedaluwarsa
from .forms import FormFilter
from .models import BagianEksporMonitoring, EksporMonitoring, LogEksporMonitoring, SlotEksporMonitoring

TTL = timedelta(hours=2)
MAX_INVENTARIS_AKTIF = 8
AKSI_PDF = "PDF_FORMULIR"  # audit action of the per-Kanwil Export PDF (older rows: "SALINAN_PDF", generic layout)


class FormEkspor(FormFilter):
    lampiran = forms.BooleanField(label="Sertakan lampiran asli dan riwayat PDF", initial=True, required=False)
    dihapus = forms.BooleanField(label="Sertakan draft soft-deleted", required=False)
    tanpa_draft = forms.BooleanField(label="Kecualikan draft aktif", required=False)
    tanpa_selesai = forms.BooleanField(label="Kecualikan pengajuan berstatus Selesai", required=False)
    tanpa_ulang = forms.BooleanField(label="Kecualikan pengajuan ulang", required=False)
    sertakan_pra_operasional = forms.BooleanField(
        label="Sertakan pengajuan sebelum 11 November 2026 (data pengujian awal)", required=False, initial=False)
    sumber = forms.ChoiceField(choices=[("", ""), ("KREDENSIAL", "Kredensial"), ("PLKB", "PLKB")], required=False,
                              widget=forms.HiddenInput)
    objek_id = forms.CharField(required=False, max_length=36, widget=forms.HiddenInput)

    def __init__(self, *args, boleh_dihapus=False, **kwargs):
        super().__init__(*args, **kwargs)
        del self.fields["q"]
        if not boleh_dihapus:
            self.fields["dihapus"].widget = forms.HiddenInput()

    def clean_sertakan_pra_operasional(self):
        # Only the browser checkbox value counts; any other spelling ("true", "1", ...) is rejected, never coerced.
        if self.data.get(self.add_prefix("sertakan_pra_operasional")) not in (None, "", "on"):
            raise forms.ValidationError("Nilai pilihan data pengujian awal tidak valid.")
        return self.cleaned_data["sertakan_pra_operasional"]

    def clean(self):
        data = super().clean()
        if data.get("kantor") and not data.get("wilayah"):
            self.add_error("kantor", "Pilih Kanwil untuk membatasi berdasarkan cabang.")
        if data.get("status") == "COMPLETED" and data.get("tanpa_selesai"):
            self.add_error("status", "Filter Selesai bertentangan dengan pengecualian pengajuan selesai.")
        if data.get("status") == "DRAFT" and data.get("tanpa_draft") and not data.get("dihapus"):
            self.add_error("status", "Filter Draft bertentangan dengan pengecualian draft aktif.")
        sumber, objek_id = data.get("sumber"), data.get("objek_id")
        if sumber or objek_id:
            try:
                if sumber == "PLKB":
                    objek_id = str(uuid.UUID(objek_id))
                elif sumber == "KREDENSIAL" and objek_id.isascii() and objek_id.isdecimal() and 0 < int(objek_id) < 2**63:
                    objek_id = str(int(objek_id))
                else:
                    raise ValueError
            except (ValueError, TypeError, AttributeError):
                self.add_error("objek_id", "ID pengajuan tidak valid.")
            else:
                data["objek"] = (sumber, objek_id)
        return data


def boleh_ekspor(user):
    return (settings.MONITORING_EKSPOR_AKTIF and user.is_authenticated and user.is_active
            and Permission.objects.filter(content_type__app_label="monitoring", codename="ekspor_nasional")
            .filter(Q(user=user) | Q(group__user=user)).exists())


def ekspor_wajib(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not boleh_ekspor(request.user):
            return galat("TANPA_IZIN", 403)
        return view(request, *args, **kwargs)
    return wrapped


def galat(kode, status, **extra):
    return JsonResponse({"galat": kode, **extra}, status=status)


# Short-lived contention (another stream of the same account, the national stream slots, request burst limit): the
# browser waits and retries the same request. Retry-After is a hint only; the server still enforces every limit.
TUNDA_SINGKAT = {"EKSPOR_SEDANG_BERJALAN": 2, "BATAS_STREAM_GLOBAL": 2, "TERLALU_BANYAK_INVENTARIS": 15}


def galat_sibuk(kode):
    response = galat(kode, 429)
    response["Retry-After"] = str(TUNDA_SINGKAT[kode])
    return response


def _galat_inventaris_aktif(aktif):
    hingga = aktif.order_by("berakhir").values_list("berakhir", flat=True).first()
    response = galat("BATAS_INVENTARIS_AKTIF", 429, tersedia_setelah=hingga.isoformat(),
                     pesan="Terlalu banyak inventaris ekspor aktif untuk akun ini.")
    response["Retry-After"] = str(max(1, ceil((hingga - timezone.now()).total_seconds())))
    return response


def _galat_kuota(ditolak):
    if ditolak.hingga is None:
        return galat(ditolak.kode, 404)
    pesan = ("Kuota lampiran inventaris ini habis. Buat inventaris baru jika kuota akun masih tersedia."
             if ditolak.kode.endswith("_INVENTARIS") else
             "Kuota lampiran akun habis. Coba lagi setelah waktu reset; inventaris baru tidak mereset kuota akun.")
    response = galat(ditolak.kode, 429, pesan=pesan, tersedia_setelah=ditolak.hingga.isoformat())
    response["Retry-After"] = str(max(1, ceil((ditolak.hingga - timezone.now()).total_seconds())))
    return response


def _sesi(key):
    return salted_hmac("monitoring.ekspor.sesi", key or "", algorithm="sha256").hexdigest()


def catat(akun_id, aksi, hasil, *, job=None, **rincian):
    LogEksporMonitoring.objects.create(akun_id=akun_id, aksi=aksi, hasil=hasil, ekspor_id=job.pk if job else None,
                                      rincian=rincian)


def _klaim(akun_id):
    slot, _ = SlotEksporMonitoring.objects.get_or_create(akun_id=akun_id)
    now = timezone.now()
    claim = uuid.uuid4()
    updated = SlotEksporMonitoring.objects.filter(pk=slot.pk, sampai__lte=now).update(
        sampai=now + timedelta(seconds=60), klaim=claim)
    return claim if updated else None


def _lepas(akun_id, claim):
    SlotEksporMonitoring.objects.filter(pk=akun_id, klaim=claim).update(sampai=timezone.now(), klaim=None)


def _job(request, job_id):
    try:
        id_ = uuid.UUID(job_id or "")
    except ValueError:
        return None
    job = EksporMonitoring.objects.filter(pk=id_, akun_id=request.user.pk, sesi=_sesi(request.session.session_key),
                                         berakhir__gt=timezone.now()).first()
    if job and job.filter.get("salinan_pdf") and job.filter.get("sertakan_pra_operasional", True):
        # Retire simple exports started before the cutoff became mandatory.
        return None
    return job if job and (not job.filter["dihapus"] or draft.boleh_kelola(request.user)) else None


def _url(job, part, **parameters):
    return f"{reverse('monitoring:ekspor_data')}?{urlencode({'job': job.pk, 'bagian': part.nomor, **parameters})}"


def _nomor(value, limit):
    if value and len(value) <= 6 and value.isascii() and value.isdecimal() and 0 < int(value) <= limit:
        return int(value)
    return None


@halaman_monitoring
@monitoring_wajib
@ekspor_wajib
@require_safe
def halaman(request):
    initial = {k: request.GET[k] for k in ("wilayah", "kantor", "sumber", "objek_id") if k in request.GET}
    return render(request, "monitoring/ekspor.html", {
        "form": FormEkspor(initial=initial, boleh_dihapus=draft.boleh_kelola(request.user)),
        "max_zip": 32 * ekspor_data.MIB, "max_file": ekspor_data.MAX_FILE,
    })


@halaman_monitoring
@monitoring_wajib
@ekspor_wajib
@require_safe
def halaman_semua(request):
    kanwil = ekspor_data.ringkasan_kanwil()
    return render(request, "monitoring/ekspor_semua.html", {
        "kanwil": kanwil, "total": {key: sum(r[key] for r in kanwil) for key in ("jumlah", "lampiran", "byte")},
        "max_file": ekspor_data.MAX_FILE, "max_zip": ekspor_data.MAX_ZIP_KANWIL,
    })


@halaman_monitoring
@monitoring_wajib
@ekspor_wajib
@require_POST
@csrf_protect
def mulai(request, semua=False):
    actor = request.user.pk
    claim = _klaim(actor)
    if claim is None:
        return galat_sibuk("EKSPOR_SEDANG_BERJALAN")
    try:
        # Existing audit records count valid, invalid and failed requests alike, per account.
        if LogEksporMonitoring.objects.filter(akun_id=actor, aksi="PERMOHONAN",
                                              waktu__gt=timezone.now() - timedelta(seconds=15)).count() >= 6:
            return galat_sibuk("TERLALU_BANYAK_INVENTARIS")
        catat(actor, "PERMOHONAN", "DIMINTA")
        return _mulai_dengan_klaim(request, actor, semua)
    finally:
        _lepas(actor, claim)


def _mulai_dengan_klaim(request, actor, semua):
    if semua:
        # One ZIP per Kanwil: the Kanwil must be one of the real master regions (the demo region is never offered).
        wid = _nomor(request.POST.get("wilayah"), 10**6 - 1)
        kanwil = Wilayah.objects.pilihan().filter(pk=wid).values("id", "nama").first() if wid else None
        if kanwil is None:
            catat(actor, "INVENTARIS", "KANWIL_TIDAK_VALID")
            return galat("KANWIL_TIDAK_VALID", 400)
        return _buat_inventaris(request, actor, queries.Filter(wilayah=kanwil["id"]), {
            "dihapus": False, "lampiran": True, "objek": None, "tanpa_draft": False,
            "tanpa_selesai": False, "tanpa_ulang": False, "sertakan_pra_operasional": False,
        }, semua=kanwil)
    form = FormEkspor(request.POST)
    if not form.is_valid():
        catat(actor, "INVENTARIS", "FILTER_TIDAK_VALID")
        # Do not echo arbitrary supplied data into the response or audit.
        return galat("FILTER_TIDAK_VALID", 400)
    d = form.cleaned_data
    if d["dihapus"] and not draft.boleh_kelola(request.user):
        catat(actor, "INVENTARIS", "TANPA_IZIN_DIHAPUS")
        return galat("TANPA_IZIN_DIHAPUS", 403)
    filters = form.nilai_valid()
    kwargs = {k: d.get(k) for k in ("dihapus", "lampiran", "objek", "tanpa_draft", "tanpa_selesai", "tanpa_ulang",
                                    "sertakan_pra_operasional")}
    return _buat_inventaris(request, actor, filters, kwargs)


def _buat_inventaris(request, actor, filters, kwargs, *, semua=False):
    f = ekspor_data.filter_job(filters, **kwargs)
    if semua:
        f["salinan_pdf"] = True
    cakupan = {}
    aktif = EksporMonitoring.objects.filter(akun_id=actor, berakhir__gt=timezone.now())
    # "Download Semua Formulir" keeps at most one live inventory per account: a new click supersedes earlier ones
    # (another tab, a reload, or a session that has since ended and can never use its inventory again), so abandoned
    # attempts cannot exhaust MAX_INVENTARIS_AKTIF and lock the operator out for the 2-hour TTL.
    digantikan = aktif.filter(filter__salinan_pdf=True) if semua else aktif.none()
    try:
        if aktif.exclude(pk__in=digantikan.values("pk")).count() >= MAX_INVENTARIS_AKTIF:
            return _galat_inventaris_aktif(aktif)
        if semua:
            with ekspor_data.pandangan_baca():
                now, rows, files, pra = ekspor_data.inventaris(filters, **kwargs, format_tersimpan=True)
                cakupan = {
                    "kanwil": semua, "kantor": ekspor_data.kantor_kanwil(semua["id"]),
                    "dihapus": sum(ekspor_data.sejak_operasional(qs).count()
                                   for qs in queries.terapkan_filter(*queries._dasar(dihapus=True), filters)),
                    "belum_terpetakan": sum(m["kantor_id"] is None for m in rows),
                }
        else:
            now, rows, files, pra = ekspor_data.inventaris(filters, **kwargs)
        job = EksporMonitoring(akun_id=actor, sesi=_sesi(request.session.session_key), filter=f,
                               waktu=now, berakhir=now + TTL, jumlah=len(rows))
        # Parts are only request batches for the browser; a Kanwil download always becomes ONE ZIP in the browser.
        parts = ekspor_data.susun_bagian(job, rows, files, semua=bool(semua))
        # The Export PDF of each submission (formulir + merged attachments) is charged to the same inventory quota.
        if semua and sum(b.byte_file for b in parts) + len(rows) * ekspor_data.MAX_PDF > kuota_ekspor.BYTE_INVENTARIS:
            raise ekspor_data.BatasEkspor("Ukuran lampiran Kanwil ini melebihi batas satu unduhan.")
        pra_operasional = {"batas": f["batas_operasional"], "disertakan": bool(f["sertakan_pra_operasional"]), "jumlah": pra}
        with transaction.atomic():
            if semua:
                lama = list(digantikan.select_for_update().values_list("pk", flat=True))
                EksporMonitoring.objects.filter(pk__in=lama).update(berakhir=timezone.now())
                for pk in lama:
                    catat(actor, "INVENTARIS", "DIGANTIKAN", job=SimpleNamespace(pk=pk), oleh=str(job.pk))
            job.save(force_insert=True)
            BagianEksporMonitoring.objects.bulk_create(parts, batch_size=100)
            catat(actor, "INVENTARIS", "SIAP", job=job, filter=f, jumlah=len(rows), bagian=len(parts),
                  file=sum(b.jumlah_file for b in parts), pra_operasional=pra_operasional)
    except ekspor_data.BatasEkspor as exc:
        catat(actor, "INVENTARIS", "BATAS", filter=f)
        return galat("BATAS_INVENTARIS", 422, pesan=f"Kanwil ini tidak dapat diunduh sebagai satu ZIP: {exc}" if semua else str(exc))
    return JsonResponse({"id": str(job.pk), "filter": f, "waktu_inventaris": now.isoformat(), "berakhir": job.berakhir.isoformat(),
                         "jumlah": len(rows), "pra_operasional": pra_operasional, "jumlah_file": sum(b.jumlah_file for b in parts),
                         "estimasi_byte_file": sum(b.byte_file for b in parts),
                         **({"cakupan": cakupan} if semua else {
                             "anggota": [[m[k] for k in ("sumber", "id", "bagian_jawaban", "wilayah_id", "kantor_id",
                                                         "kategori", "status", "periode", "nomor")] for m in rows]
                         }),
                         "bagian": [{"nomor": b.nomor, "wilayah_id": b.wilayah_id,
                                     "jumlah": b.jumlah, "jumlah_file": b.jumlah_file, "url": _url(job, b)} for b in parts]})


def _masih_berwenang(session_key, actor, job, member):
    store = import_module(settings.SESSION_ENGINE).SessionStore(session_key=session_key)
    request = SimpleNamespace(session=store)
    user = get_user(request)
    return (user.pk == actor and timezone.now() < job.berakhir and not sesi_kedaluwarsa(request)
            and punya_izin(user) and boleh_ekspor(user)
            and (not job.filter["dihapus"] or draft.boleh_kelola(user))
            and ekspor_data.pengajuan_tersedia(job, member).exists())


class _Stream:
    """Close transport and release the lease even if WSGI never advances the body iterator."""

    def __init__(self, stack, chunks, done):
        self.stack, self.chunks, self.done = stack, chunks, done
        self.hasil = "TERPUTUS"
        self.closed = False

    def __iter__(self):
        try:
            yield from self.chunks
            self.hasil = "BYTE_TERVERIFIKASI"
        except (OSError, SuspiciousFileOperation):
            self.hasil = "STREAM_GAGAL"
            # A declared Content-Length with a missing final chunk makes failure observable by fetch.
        finally:
            self.close()

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.stack.close()
            finally:
                self.done(self.hasil)


def _file(request, job, part, pos):
    actor, key = request.user.pk, request.session.session_key
    f = part.rencana["lampiran"][pos - 1]
    m = f["anggota"]
    rincian = {"bagian": part.nomor, "urutan": pos, "jenis": f["jenis"]}
    if f["galat"] or not ekspor_data.pengajuan_tersedia(job, m).exists():
        catat(actor, "BERKAS", "TIDAK_TERSEDIA", job=job, **rincian)
        return galat("BERKAS_TIDAK_TERSEDIA", 404)
    obj = ekspor_data.lampiran_tersedia(m, f)
    if obj is None:
        catat(actor, "BERKAS", "REFERENSI_BERUBAH", job=job, **rincian)
        return galat("REFERENSI_BERUBAH", 409)
    claim = _klaim(actor)
    if claim is None:
        return galat_sibuk("EKSPOR_SEDANG_BERJALAN")
    try:
        global_claim = batas_global.ambil()
    except BaseException:
        _lepas(actor, claim)
        raise
    if global_claim is None:
        _lepas(actor, claim)
        return galat_sibuk("BATAS_STREAM_GLOBAL")
    stack = ExitStack()
    deadline = monotonic() + TIMEOUT

    def done(hasil):
        try:
            catat(actor, "BERKAS", hasil, job=job, **rincian)
        finally:
            try:
                batas_global.lepas(global_claim)
            finally:
                _lepas(actor, claim)

    try:
        ditolak = kuota_ekspor.reservasi_byte(actor, job, f["byte"])
        if ditolak:
            done(ditolak.kode)
            return _galat_kuota(ditolak)
        catat(actor, "BERKAS", "DIMINTA", job=job, byte_direservasi=f["byte"], **rincian)
        format_berkas = {"format_tersimpan": True} if job.filter.get("salinan_pdf") else {}
        chunks = stack.enter_context(buka_stream(obj.file, f["byte"], **format_berkas))
    except (FileNotFoundError, OSError, SuspiciousFileOperation) as exc:
        stack.close()
        hilang = isinstance(exc, FileNotFoundError)
        done("FILE_HILANG" if hilang else "STREAM_GAGAL")
        return galat("FILE_HILANG" if hilang else "STREAM_GAGAL", 404 if hilang else 503)
    except BaseException:
        stack.close()
        batas_global.lepas(global_claim)
        _lepas(actor, claim)
        raise
    verified = cek_stream(chunks, f["byte"], f["sha256"], lambda: _masih_berwenang(key, actor, job, m), deadline)
    response = StreamingHttpResponse(_Stream(stack, verified, done), content_type="application/octet-stream")
    response["Content-Length"] = str(f["byte"])
    response["Content-Disposition"] = 'attachment; filename="lampiran.bin"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _pdf_formulir(request, job, part, pos):
    """Export PDF of one submission rendered read-only with its ORIGINAL generator and template
    (apps/export_pdf/baca_saja.py): any status, nothing written except the audit row and quota."""
    from apps.export_pdf import baca_saja

    actor = request.user.pk
    claim = _klaim(actor)
    if claim is None:
        return galat_sibuk("EKSPOR_SEDANG_BERJALAN")
    try:
        global_claim = batas_global.ambil()
        if global_claim is None:
            return galat_sibuk("BATAS_STREAM_GLOBAL")
        try:
            member = part.rencana["anggota"][pos - 1]
            rincian = {"job": job, "bagian": part.nomor, "urutan": pos}
            try:
                # Database reads in one short read-only snapshot; attachments are read from storage afterwards.
                with ekspor_data.pandangan_baca():
                    found = ekspor_data.objek_ekspor(job, member)
                    if found is not None:
                        obj, status = found
                        bahan = baca_saja.formulir(obj)
                if found is None:  # audit is written outside the read-only transaction
                    catat(actor, AKSI_PDF, "TIDAK_TERSEDIA", **rincian)
                    return galat("JAWABAN_TIDAK_TERSEDIA", 404)
                hasil = baca_saja.selesaikan(bahan)
            except baca_saja.RenderGagal as exc:
                # Codes only: renderer errors can contain user-entered text and are never passed to logs.
                catat(actor, AKSI_PDF, exc.kode, **rincian)
                if exc.kode == "BATAS_UKURAN_PDF":
                    return galat("BATAS_PDF", 422)
                return galat("PDF_GAGAL", 503 if exc.kode == "STORAGE_GAGAL" else 500)
            if not _masih_berwenang(request.session.session_key, actor, job, member):
                catat(actor, AKSI_PDF, "TANPA_IZIN", **rincian)
                return galat("TANPA_IZIN", 403)
            ditolak = kuota_ekspor.reservasi_byte(actor, job, len(hasil.data))
            if ditolak:
                catat(actor, AKSI_PDF, ditolak.kode, **rincian)
                return _galat_kuota(ditolak)
            catat(actor, AKSI_PDF, "TERSEDIA", byte_direservasi=len(hasil.data), lampiran=hasil.lampiran,
                  catatan=hasil.catatan, **rincian)
            response = HttpResponse(hasil.data, content_type="application/pdf")
            response["X-Ekspor-SHA256"] = hasil.sha256
            response["X-Ekspor-Status"] = status
            response["X-Ekspor-Lampiran"] = hasil.lampiran
            response["X-Ekspor-Catatan"] = ",".join(hasil.catatan)
            response["X-Content-Type-Options"] = "nosniff"
            response["Content-Disposition"] = 'attachment; filename="formulir.pdf"'
            return response
        finally:
            batas_global.lepas(global_claim)
    finally:
        _lepas(actor, claim)


@halaman_monitoring
@monitoring_wajib
@ekspor_wajib
@require_safe
def data(request):
    job = _job(request, request.GET.get("job"))
    salinan = job and job.filter.get("salinan_pdf")
    if request.method == "GET" and ("file" in request.GET or (salinan and "anggota" in request.GET)):
        ditolak = kuota_ekspor.hitung_request(request.user.pk, job)
        if ditolak:
            return _galat_kuota(ditolak)
    part_no = _nomor(request.GET.get("bagian"), ekspor_data.MAX_BAGIAN)
    part = job.bagian.filter(nomor=part_no).first() if job and part_no else None
    if part is None:
        return galat("BAGIAN_TIDAK_TERSEDIA", 404)
    members, files = part.rencana["anggota"], part.rencana["lampiran"]
    if "file" in request.GET:
        pos = _nomor(request.GET.get("file"), len(files))
        return _file(request, job, part, pos) if pos and request.method == "GET" else galat("FILE_TIDAK_TERSEDIA", 404)
    if "anggota" in request.GET:
        pos = _nomor(request.GET.get("anggota"), len(members))
        if salinan:
            return _pdf_formulir(request, job, part, pos) if pos and request.method == "GET" else galat("PDF_TIDAK_TERSEDIA", 404)
        try:
            hasil = ekspor_data.jawaban(job, members[pos - 1], dengan_panjang=True) if pos else None
        except ekspor_data.BatasEkspor:
            catat(request.user.pk, "JAWABAN", "BATAS", job=job, bagian=part_no, urutan=pos)
            return galat("BATAS_JAWABAN", 422)
        catat(request.user.pk, "JAWABAN", "TERSEDIA" if hasil else "TIDAK_TERSEDIA", job=job, bagian=part_no, urutan=pos)
        if not hasil:
            return galat("JAWABAN_TIDAK_TERSEDIA", 404)
        payload, panjang = hasil
        response = HttpResponse(payload, content_type="application/json")
        response["X-Ekspor-Jawaban-Bytes"] = str(panjang)
        return response
    tersedia = ekspor_data.anggota_bagian_tersedia(job, [*members, *(f["anggota"] for f in files)])

    def terbuka(m):
        return (m["sumber"], m["id"]) in tersedia

    def tampil(m):
        if terbuka(m):
            return m
        return {**{key: m[key] for key in ("id", "sumber", "kanwil", "cabang", "wilayah_id", "kantor_id")},
                "nama": "Tidak tersedia", "galat": "CAKUPAN_BERUBAH"}

    catat(request.user.pk, "BAGIAN", "INVENTARIS_DIBACA", job=job, bagian=part_no)
    return JsonResponse({"nomor": part_no, "wilayah_id": part.wilayah_id,
                         "anggota": [{**tampil(m), "url": _url(job, part, anggota=i) if terbuka(m) else None}
                                     for i, m in enumerate(members, 1)],
                         "lampiran": [({**{k: v for k, v in f.items() if k != "sidik"}, "url": _url(job, part, file=i)}
                                       if terbuka(f["anggota"]) else {"jenis": f["jenis"], "id": f["id"], "nama": "",
                                           "anggota": tampil(f["anggota"]), "bagian_jawaban": f["bagian_jawaban"],
                                           "galat": "CAKUPAN_BERUBAH"}) for i, f in enumerate(files, 1)]})


@halaman_monitoring
@monitoring_wajib
@ekspor_wajib
@require_POST
@csrf_protect
def lapor(request):
    job = _job(request, request.POST.get("job"))
    if job and job.filter.get("salinan_pdf") and request.POST.get("bagian") == "0":
        # Bagian 0 = the single Kanwil ZIP assembled from every request batch of this inventory.
        no, total = 0, job.bagian.aggregate(jumlah=Sum("jumlah"), jumlah_file=Sum("jumlah_file"))
        part = SimpleNamespace(jumlah=total["jumlah"] or 0, jumlah_file=total["jumlah_file"] or 0)
    else:
        no = _nomor(request.POST.get("bagian"), ekspor_data.MAX_BAGIAN)
        part = job.bagian.filter(nomor=no).only("jumlah", "jumlah_file").first() if job and no else None
    if not part:
        return galat("BAGIAN_TIDAK_TERSEDIA", 404)
    hasil = request.POST.get("hasil")
    jf = _nomor(request.POST.get("jawaban_gagal"), part.jumlah + 1)
    ff = _nomor(request.POST.get("file_gagal"), part.jumlah_file + 1)
    # DISERAHKAN only records that the page handed the finished ZIP to the browser's download mechanism; browsers do not
    # tell the page whether the file was actually written, so nothing here claims it was saved.
    unduhan = request.POST.get("unduhan", "")
    # Optional fingerprint of the finished ZIP so the operator can compare it with the downloaded file.
    sha256_zip = request.POST.get("sha256_zip", "")
    byte_zip = request.POST.get("byte_zip", "")
    zip_sah = (not sha256_zip and not byte_zip) or (
        no == 0 and hasil != "GAGAL" and re.fullmatch(r"[0-9a-f]{64}", sha256_zip) is not None
        and byte_zip.isascii() and byte_zip.isdecimal() and 0 < len(byte_zip) <= 13)
    if (hasil not in {"LENGKAP", "PARSIAL", "GAGAL"} or jf is None or ff is None
            or (hasil != "GAGAL" and (hasil == "LENGKAP") != (jf == ff == 1))
            or unduhan not in ("", "DISERAHKAN") or (unduhan and hasil == "GAGAL") or not zip_sah):
        return galat("HASIL_TIDAK_VALID", 400)
    zip_info = {"sha256_zip": sha256_zip, "byte_zip": int(byte_zip)} if sha256_zip else {}
    catat(request.user.pk, "HASIL_BROWSER", hasil, job=job, bagian=no, jumlah=part.jumlah,
          jawaban_gagal=jf - 1, jumlah_file=part.jumlah_file, file_gagal=ff - 1,
          **({"unduhan": unduhan} if unduhan else {}), **zip_info)
    return JsonResponse({"tercatat": True})
