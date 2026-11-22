"""Read-only streaming for export. Existing upload/OCR adapters are unchanged."""

import hashlib
import os
import re
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

import requests

from .storage import PenyimpananBlobPrivat, PenyimpananDokumenPrivat

CHUNK = 64 * 1024
TIMEOUT = 40  # plus at most one connect/read timeout, below the 60-second function limit
_KEY = re.compile(r"(?:[a-z0-9_]+/)+[a-f0-9]{32}\.(?:pdf|jpg|jpeg|png|xlsx)", re.ASCII)
_KEY_FORMAT_TERSIMPAN = re.compile(r"(?:[a-z0-9_]+/)+[a-f0-9]{32}\.[a-zA-Z0-9]{1,12}", re.ASCII)

_TOKEN = re.compile(r"vercel_blob_rw_([a-zA-Z0-9]{1,48})_[a-zA-Z0-9_-]+", re.ASCII)


class GalatStream(OSError):
    pass


def ekstensi_tersimpan(name, default):
    return name.rpartition(".")[2] if _KEY_FORMAT_TERSIMPAN.fullmatch(name) else default


def _tujuan_blob(name, token, *, format_tersimpan=False):
    match = _TOKEN.fullmatch(token)
    key = _KEY_FORMAT_TERSIMPAN if format_tersimpan else _KEY
    if not match or not key.fullmatch(name):
        raise GalatStream("Konfigurasi atau kunci Blob tidak valid.")
    # Same private delivery endpoint and cache bypass as the pinned Vercel SDK.
    return f"https://{match[1].lower()}.private.blob.vercel-storage.com/{name}?cache=0"


@contextmanager
def buka_stream(file, ukuran, *, format_tersimpan=False):
    """Yield bounded chunks; no implicit retries, redirects, upstream decompression or unbounded reads."""
    if not file.name:
        raise FileNotFoundError
    if isinstance(file.storage, PenyimpananBlobPrivat):
        token = os.environ.get("BLOB_READ_WRITE_TOKEN", "")
        url = _tujuan_blob(file.name, token, format_tersimpan=format_tersimpan)
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.get(url, headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"},
                                 stream=True, timeout=(4, 6), allow_redirects=False) as response:
                    if response.status_code == 404:
                        raise FileNotFoundError
                    panjang = response.headers.get("Content-Length")
                    if (response.status_code != 200 or response.headers.get("Content-Encoding", "identity") != "identity"
                            or (panjang is not None and panjang != str(ukuran))):
                        raise GalatStream("Respons Blob tidak valid.")
                    yield response.iter_content(chunk_size=CHUNK)
        except requests.RequestException:
            raise GalatStream("Pembacaan Blob gagal.") from None
    elif isinstance(file.storage, PenyimpananDokumenPrivat):
        root = Path(file.storage.location).resolve()
        path = Path(file.storage.path(file.name)).resolve()
        if not path.is_relative_to(root):
            raise GalatStream("Path sumber tidak valid.")
        with path.open("rb") as sumber:
            if os.fstat(sumber.fileno()).st_size != ukuran:
                raise GalatStream("Ukuran sumber berubah.")
            yield iter(lambda: sumber.read(CHUNK), b"")
    else:
        raise GalatStream("Storage tidak mendukung streaming ekspor.")


def cek_stream(chunks, ukuran, sha256, berwenang, deadline):
    """Hold back the final chunk until length/hash pass, so failure always truncates the HTTP body."""
    hash_ = hashlib.sha256()
    jumlah = 0
    sebelumnya = b""
    cek_berikut = 0
    for chunk in chunks:
        now = monotonic()
        if now >= deadline:
            raise GalatStream("Batas waktu pembacaan.")
        if now >= cek_berikut:
            if not berwenang():
                raise GalatStream("Akses telah berakhir.")
            cek_berikut = now + 3
        jumlah += len(chunk)
        if jumlah > ukuran:
            raise GalatStream("Sumber lebih besar dari inventaris.")
        hash_.update(chunk)
        if sebelumnya:
            yield sebelumnya
        sebelumnya = chunk
    if jumlah != ukuran or (sha256 and hash_.hexdigest() != sha256):
        raise GalatStream("Integritas sumber tidak cocok.")
    if monotonic() >= deadline or not berwenang():
        raise GalatStream("Akses atau waktu telah berakhir.")
    if sebelumnya:
        yield sebelumnya
