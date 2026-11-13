"""Klien Vercel Blob PALSU (di memori) untuk test adapter PenyimpananBlobPrivat. Tidak ada koneksi jaringan/store nyata.

Meniru permukaan SDK Python `vercel.blob.BlobClient` yang dipakai adapter (context manager; put/get/head/delete).
Menolak akses selain "private" dan mencatat setiap panggilan agar test dapat memastikan tidak ada Blob publik.
"""

from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock


class BlobNotFoundError(Exception):
    """Nama kelas sama dengan vercel.blob.errors.BlobNotFoundError (adapter mengenalinya dari nama kelas)."""


class BlobError(Exception):
    pass


class PenyimpananPalsu:
    """Isi 'store': {pathname: bytes} + catatan panggilan; dibagi antar klien (seperti store sungguhan)."""

    def __init__(self):
        self.objek = {}
        self.tipe = {}
        self.panggilan = []
        self.gagal = {}  # operasi -> exception yang dilempar (mis. {"put": OSError(...)})

    def klien(self):
        return KlienBlobPalsu(self)


class KlienBlobPalsu:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def _catat(self, operasi, **kw):
        self.store.panggilan.append((operasi, kw))
        if operasi in self.store.gagal:
            raise self.store.gagal[operasi]

    def put(self, path, body, *, access="public", content_type=None, add_random_suffix=False, overwrite=False, **kw):
        self._catat("put", path=path, access=access, content_type=content_type, add_random_suffix=add_random_suffix, overwrite=overwrite)
        assert access == "private", "Hanya Blob PRIVATE yang boleh dipakai"
        if path in self.store.objek and not overwrite:
            raise BlobError("sudah ada")
        self.store.objek[path] = bytes(body)
        self.store.tipe[path] = content_type
        return SimpleNamespace(url=f"https://store.private.blob.example/{path}", pathname=path)

    def get(self, url_or_path, *, access="public", use_cache=True, **kw):
        self._catat("get", path=url_or_path, access=access, use_cache=use_cache)
        assert access == "private", "Hanya Blob PRIVATE yang boleh dipakai"
        if url_or_path not in self.store.objek:
            raise BlobNotFoundError()
        isi = self.store.objek[url_or_path]
        return SimpleNamespace(content=isi, size=len(isi), status_code=200, pathname=url_or_path)

    def head(self, url_or_path, **kw):
        self._catat("head", path=url_or_path)
        if url_or_path not in self.store.objek:
            raise BlobNotFoundError()
        return SimpleNamespace(size=len(self.store.objek[url_or_path]), pathname=url_or_path)

    def iter_objects(self, *, prefix=None, **kw):
        """Daftar objek (hanya dipakai skrip migrasi ke VPS, apps.documents.migrasi_blob); dicatat sebagai operasi 'list'."""
        self._catat("list", prefix=prefix)
        for path in sorted(self.store.objek):
            if prefix is None or path.startswith(prefix):
                yield SimpleNamespace(pathname=path, size=len(self.store.objek[path]), url=f"https://store.private.blob.example/{path}")

    def delete(self, url_or_path, **kw):
        self._catat("delete", path=url_or_path)
        if url_or_path not in self.store.objek:
            raise BlobNotFoundError()
        del self.store.objek[url_or_path]


def pasang_blob_palsu(test, store=None):
    """Alihkan SELURUH storage dokumen aplikasi ke Blob palsu selama test (dibatalkan otomatis).

    Mengganti singleton `penyimpanan_dokumen()` dan storage pada semua FileField dokumen
    (Dokumen, ExportPDF, PDFBertandaTangan). Mengembalikan (store, adapter).
    """
    from apps.documents import storage
    from apps.documents.models import Dokumen
    from apps.export_pdf.models import ExportPDF, PDFBertandaTangan

    store = store or PenyimpananPalsu()
    adapter = storage.PenyimpananBlobPrivat(pabrik_klien=store.klien)
    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(storage, "_penyimpanan", adapter))
        for model in (Dokumen, ExportPDF, PDFBertandaTangan):
            stack.enter_context(mock.patch.object(model._meta.get_field("file"), "storage", adapter))
        test.addCleanup(stack.pop_all().close)
    return store, adapter
