"""Salin dokumen dari Vercel Blob (private) ke folder filesystem untuk pindah ke VPS, dengan verifikasi SHA-256.

KETENTUAN KERAS (diuji di apps/documents/tests/test_migrasi_blob.py):
- Terhadap Blob modul ini HANYA MEMBACA: iter_objects, head, get. Tidak pernah put/delete/copy/upload.
- Terhadap database hanya SELECT (daftar rujukan berkas).
- Tidak pernah menimpa berkas tujuan (os.link atau O_CREAT|O_EXCL; tanpa rename/replace), juga saat ada penulis lain bersamaan;
  isi berbeda dilaporkan sebagai konflik. Tidak pernah menghapus berkas apa pun kecuali berkas yang baru saja dibuatnya sendiri
  (berkas sementara, atau berkas tujuan yang dibuat eksklusif lalu gagal diverifikasi).
- Tidak mencetak token, URL berotorisasi, nama file asli dokumen, maupun isi dokumen. Manifest hanya berisi jalur logis
  (generated_pdf/<uuid>.pdf dan sejenisnya, bukan nama dari pengguna), ukuran, dan SHA-256.

Sumber kebenaran integritas: kolom `sha256` dan `ukuran_byte` yang disimpan database untuk setiap berkas (Dokumen, ExportPDF,
PDFBertandaTangan). Salinan diterima hanya bila ukuran dan SHA-256-nya sama dengan database DAN dengan ukuran di daftar Blob.
"""

import hashlib
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from django.apps import apps
from django.db import models

# Status per berkas pada manifest.
DISALIN = "disalin"
SUDAH_ADA_SAMA = "sudah_ada_sama"
DIPERIKSA = "diperiksa_dry_run"
KONFLIK = "konflik_berkas_berbeda"
TIDAK_ADA_DI_BLOB = "tidak_ada_di_blob"
UKURAN_BLOB_BEDA = "ukuran_blob_tidak_cocok"
TIDAK_COCOK_DB = "tidak_cocok_database"
NAMA_TIDAK_AMAN = "nama_tidak_aman"
GAGAL_BACA = "gagal_baca_blob"
GAGAL_TULIS = "gagal_tulis"
HILANG = "hilang_di_tujuan"
BERBEDA_DI_TUJUAN = "berbeda_dengan_manifest_atau_database"
TIDAK_DIKENAL = "tidak_dikenal_di_tujuan"

STATUS_BAIK = {DISALIN, SUDAH_ADA_SAMA, DIPERIKSA}
STATUS_PERINGATAN = {TIDAK_DIKENAL}  # bukan kegagalan; berkas tanpa rujukan

POLA_NAMA = re.compile(r"[A-Za-z0-9._\-]+(?:/[A-Za-z0-9._\-]+)*")  # nama logis app: <subfolder>/<uuid>.<ekstensi>
BLOK = 1024 * 1024


@dataclass
class Rujukan:
    """Satu baris database yang menunjuk ke satu berkas (tanpa data pribadi: hanya model, pk, ukuran, hash)."""

    model: str
    pk: int
    ukuran: int | None = None
    sha256: str | None = None


@dataclass
class Hasil:
    pathname: str
    status: str
    ukuran: int | None = None
    sha256: str | None = None
    rujukan_db: int = 0
    yatim_blob: bool = False  # ada di Blob tetapi tidak ada rujukan database (tetap disalin, hanya ditandai)
    catatan: str = ""

    def baik(self):
        return self.status in STATUS_BAIK

    def sebagai_dict(self):
        return {k: v for k, v in self.__dict__.items() if v not in (None, "")}


@dataclass
class Ringkasan:
    hasil: list = field(default_factory=list)

    def hitung(self):
        total = {}
        for h in self.hasil:
            total[h.status] = total.get(h.status, 0) + 1
        return total

    @property
    def masalah(self):
        return [h for h in self.hasil if h.status not in STATUS_BAIK and h.status not in STATUS_PERINGATAN]

    @property
    def yatim(self):
        return [h for h in self.hasil if h.yatim_blob]


def normalisasi(nama):
    """Nama logis seperti yang dipakai storage aplikasi (garis miring maju)."""
    return str(nama).replace("\\", "/")


def nama_aman(nama):
    """Hanya jalur relatif sederhana tanpa '..', tanpa awalan '/', tanpa karakter aneh (nama aplikasi = <subfolder>/<uuid>.<ekstensi>)."""
    return bool(POLA_NAMA.fullmatch(nama)) and all(bagian not in (".", "..") for bagian in nama.split("/"))


def jalur_tujuan(tujuan: Path, nama: str) -> Path:
    """Jalur absolut di dalam `tujuan`; ValueError bila nama tidak aman atau keluar dari folder tujuan."""
    if not nama_aman(nama):
        raise ValueError("nama berkas tidak aman")
    akar = tujuan.resolve()
    jalur = (akar / nama).resolve()
    if not jalur.is_relative_to(akar) or jalur == akar:
        raise ValueError("jalur keluar dari folder tujuan")
    return jalur


def sha256_berkas(jalur: Path):
    h = hashlib.sha256()
    ukuran = 0
    with open(jalur, "rb") as f:
        while blok := f.read(BLOK):
            h.update(blok)
            ukuran += len(blok)
    return h.hexdigest(), ukuran


def rujukan_db(using=None):
    """{nama berkas: [Rujukan]} dari SEMUA FileField di semua model. Hanya SELECT; kolom sha256/ukuran_byte dibaca bila ada."""
    hasil = {}
    for model in apps.get_models():
        kolom_berkas = [f for f in model._meta.concrete_fields if isinstance(f, models.FileField)]
        if not kolom_berkas:
            continue
        nama_field = {f.name for f in model._meta.concrete_fields}
        ekstra = [n for n in ("sha256", "ukuran_byte") if n in nama_field]
        for kolom in kolom_berkas:
            qs = model._base_manager.using(using).exclude(**{kolom.name: ""}).exclude(**{f"{kolom.name}__isnull": True})
            for baris in qs.values_list("pk", kolom.name, *ekstra).iterator():
                pk, nama, *sisa = baris
                nilai = dict(zip(ekstra, sisa))
                hasil.setdefault(normalisasi(nama), []).append(
                    Rujukan(model._meta.label, pk, nilai.get("ukuran_byte"), nilai.get("sha256"))
                )
    return hasil


def _tidak_ditemukan(exc):
    return any(k.__name__ == "BlobNotFoundError" for k in type(exc).__mro__)


def daftar_blob(klien, prefiks=None):
    """{pathname: ukuran} dari daftar objek Blob (hanya membaca)."""
    hasil = {}
    for prefix in prefiks or [None]:
        for item in klien.iter_objects(prefix=prefix):
            hasil[normalisasi(item.pathname)] = getattr(item, "size", None)
    return hasil


def _bandingkan_db(data_sha, data_ukuran, rujukan):
    """Daftar alasan ketidakcocokan terhadap SEMUA rujukan database (kosong = cocok / tidak ada data pembanding)."""
    alasan = []
    for r in rujukan:
        if r.sha256 and r.sha256.lower() != data_sha:
            alasan.append(f"sha256 berbeda ({r.model}#{r.pk})")
        if r.ukuran is not None and r.ukuran != data_ukuran:
            alasan.append(f"ukuran berbeda ({r.model}#{r.pk})")
    return alasan


def salin_semua(klien, tujuan: Path, rujukan, *, prefiks=None, batas=None, dry_run=False, laporkan=None):
    """Salin (atau, dry_run, hanya periksa) semua berkas Blob + semua berkas yang dirujuk database ke `tujuan`.

    Mengembalikan Ringkasan. `laporkan(hasil)` dipanggil per berkas (untuk progres). Blob hanya dibaca.
    """
    ringkasan = Ringkasan()
    ukuran_daftar = daftar_blob(klien, prefiks)
    nama_semua = sorted(set(ukuran_daftar) | set(rujukan))
    if batas:
        nama_semua = nama_semua[:batas]
    for nama in nama_semua:
        h = _satu(klien, tujuan, nama, ukuran_daftar.get(nama), nama in ukuran_daftar, rujukan.get(nama, []), dry_run)
        h.yatim_blob = nama in ukuran_daftar and not rujukan.get(nama)
        ringkasan.hasil.append(h)
        if laporkan:
            laporkan(h)
    return ringkasan


def _satu(klien, tujuan, nama, ukuran_daftar, ada_di_daftar, rujukan, dry_run):
    h = Hasil(pathname=nama, status=GAGAL_BACA, rujukan_db=len(rujukan))
    try:
        jalur = jalur_tujuan(tujuan, nama)
    except ValueError:
        h.status = NAMA_TIDAK_AMAN
        return h

    if dry_run:
        h.ukuran = ukuran_daftar
        if ada_di_daftar:
            h.status = DIPERIKSA
        else:  # dirujuk database tetapi tidak muncul di daftar: pastikan lewat head sebelum menyebutnya hilang
            try:
                head = klien.head(nama)
                h.status, h.ukuran = DIPERIKSA, getattr(head, "size", None)
            except Exception as exc:  # noqa: BLE001 - hanya nama kelas galat yang dicatat
                h.status, h.catatan = (TIDAK_ADA_DI_BLOB, "") if _tidak_ditemukan(exc) else (GAGAL_BACA, type(exc).__name__)
        return h

    try:
        hasil_get = klien.get(nama, access="private", use_cache=False)
        data = bytes(hasil_get.content)
    except Exception as exc:  # noqa: BLE001
        h.status = TIDAK_ADA_DI_BLOB if _tidak_ditemukan(exc) else GAGAL_BACA
        h.catatan = "" if _tidak_ditemukan(exc) else type(exc).__name__
        return h

    h.sha256, h.ukuran = hashlib.sha256(data).hexdigest(), len(data)
    if ukuran_daftar is not None and ukuran_daftar != len(data):
        h.status, h.catatan = UKURAN_BLOB_BEDA, f"daftar Blob {ukuran_daftar} byte, terunduh {len(data)} byte"
        return h
    alasan = _bandingkan_db(h.sha256, h.ukuran, rujukan)
    if alasan:
        h.status, h.catatan = TIDAK_COCOK_DB, "; ".join(alasan)[:300]
        return h

    if jalur.exists():
        try:
            sha_ada, _ = sha256_berkas(jalur)
        except OSError as exc:
            h.status, h.catatan = GAGAL_TULIS, type(exc).__name__
            return h
        h.status = SUDAH_ADA_SAMA if sha_ada == h.sha256 else KONFLIK
        return h

    sementara = jalur.with_name(f".tmp-{secrets.token_hex(8)}")
    try:
        os.makedirs(jalur.parent, mode=0o700, exist_ok=True)
        with open(sementara, "xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        sha_tulis, ukuran_tulis = sha256_berkas(sementara)  # baca ULANG dari disk sebelum dipasang
        if sha_tulis != h.sha256 or ukuran_tulis != len(data):
            h.status, h.catatan = GAGAL_TULIS, "verifikasi baca-ulang dari disk gagal"
            return h
        os.chmod(sementara, 0o600)
        h.status = _pasang_tanpa_menimpa(sementara, jalur, data, h.sha256)
    except OSError as exc:
        h.status, h.catatan = GAGAL_TULIS, type(exc).__name__
    finally:
        try:
            sementara.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return h


def _bandingkan_yang_ada(jalur: Path, sha_baru: str):
    sha_ada, _ = sha256_berkas(jalur)
    return SUDAH_ADA_SAMA if sha_ada == sha_baru else KONFLIK


def _pasang_tanpa_menimpa(sementara: Path, jalur: Path, data: bytes, sha_baru: str):
    """Pasang berkas ke `jalur` TANPA PERNAH menimpa, juga bila proses lain menulis tujuan yang sama pada saat bersamaan.

    1) os.link(sementara, jalur): atomik dan gagal (FileExistsError) bila tujuan sudah ada.
    2) Sistem berkas tanpa hard link: tulis langsung ke `jalur` dengan O_CREAT|O_EXCL (kernel menolak bila sudah ada).
       Tidak ada os.replace/rename: keduanya menimpa tujuan tanpa syarat, sehingga cek "belum ada" lalu rename = race.
    Bila tujuan ternyata sudah ada, isinya dibandingkan: sama = sudah ada, beda = konflik (tidak diubah)."""
    try:
        os.link(sementara, jalur)
        return DISALIN
    except FileExistsError:
        return _bandingkan_yang_ada(jalur, sha_baru)
    except OSError:
        return _tulis_eksklusif(jalur, data, sha_baru)


def _tulis_eksklusif(jalur: Path, data: bytes, sha_baru: str):
    try:
        fd = os.open(jalur, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        return _bandingkan_yang_ada(jalur, sha_baru)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if sha256_berkas(jalur)[0] != sha_baru:
            raise OSError("verifikasi baca-ulang gagal")
        return DISALIN
    except BaseException:
        # Berkas ini dibuat EKSKLUSIF oleh proses ini (O_EXCL), jadi pasti bukan milik pihak lain: aman dibersihkan.
        jalur.unlink(missing_ok=True)
        raise


def verifikasi_tujuan(tujuan: Path, rujukan, manifest=None):
    """Periksa folder tujuan (tanpa menyentuh Blob): setiap rujukan database ada dan cocok (ukuran + SHA-256), setiap entri
    manifest masih utuh, dan berkas tanpa rujukan/manifest dilaporkan sebagai peringatan."""
    ringkasan = Ringkasan()
    dikenal = set()
    entri = {m["pathname"]: m for m in (manifest or [])}
    for nama in sorted(set(rujukan) | set(entri)):
        dikenal.add(nama)
        h = Hasil(pathname=nama, status=SUDAH_ADA_SAMA, rujukan_db=len(rujukan.get(nama, [])))
        try:
            jalur = jalur_tujuan(tujuan, nama)
        except ValueError:
            h.status = NAMA_TIDAK_AMAN
            ringkasan.hasil.append(h)
            continue
        if not jalur.is_file():
            h.status = HILANG
        else:
            try:
                h.sha256, h.ukuran = sha256_berkas(jalur)
            except OSError as exc:
                h.status, h.catatan = GAGAL_BACA, type(exc).__name__
                ringkasan.hasil.append(h)
                continue
            alasan = _bandingkan_db(h.sha256, h.ukuran, rujukan.get(nama, []))
            m = entri.get(nama)
            if m and m.get("sha256") and m["sha256"] != h.sha256:
                alasan.append("sha256 berbeda dari manifest")
            if alasan:
                h.status, h.catatan = BERBEDA_DI_TUJUAN, "; ".join(alasan)[:300]
        ringkasan.hasil.append(h)
    if tujuan.is_dir():
        for jalur in sorted(tujuan.rglob("*")):
            if jalur.is_file() and not jalur.name.startswith(".tmp-"):
                nama = jalur.relative_to(tujuan).as_posix()
                if nama not in dikenal:
                    ringkasan.hasil.append(Hasil(pathname=nama, status=TIDAK_DIKENAL, ukuran=jalur.stat().st_size))
    return ringkasan


def tulis_manifest(jalur: Path, ringkasan: Ringkasan):
    """JSON Lines: satu objek per berkas. Mode 0600 (berisi jalur dan hash dokumen sensitif)."""
    fd = os.open(jalur, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for h in ringkasan.hasil:
            f.write(json.dumps(h.sebagai_dict(), ensure_ascii=False, sort_keys=True) + "\n")


def baca_manifest(jalur: Path):
    with open(jalur, encoding="utf-8") as f:
        return [json.loads(baris) for baris in f if baris.strip()]
