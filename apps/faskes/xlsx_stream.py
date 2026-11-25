"""Pembaca XLSX streaming (hanya library standar) untuk file berukuran besar.

Mengapa tidak memakai openpyxl untuk membaca? Dataset DKI Jakarta berisi satu
sheet berukuran ~665 MB XML tanpa metadata dimensi. Mode read-only openpyxl
mem-parse seluruh sheet hanya untuk mencari dimensi tersebut, lalu mem-parse
ulang saat membaca baris; mode biasa memuat semua sel ke memori. Pembaca ini
membaca sheet satu kali, baris demi baris, dan hanya mengambil kolom yang
diminta sehingga memori tetap kecil dan data yang tidak dibutuhkan (mis. data
pribadi pada dataset klaim) tidak ikut diproses.

Yang dibaca hanya nilai sel: teks -> str, angka -> int/float, boolean -> bool.
Style, format tanggal, dan formula tidak ditafsirkan. File tidak pernah ditulis.
"""

import posixpath
import zipfile
# Keamanan (bandit B314/B405): XML di sini hanya dari berkas master yang dibaca perintah import_faskes milik pemilik (bukan
# unggahan web). expat Python 3.12 tidak me-resolve entitas eksternal dan menahan "billion laughs". Lihat docs/SECURITY-AUDIT.md.
from xml.etree.ElementTree import ParseError, fromstring, iterparse  # nosec B405

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
_ROW, _C, _V, _IS, _T, _R = (_MAIN + tag for tag in ("row", "c", "v", "is", "t", "r"))


class XlsxError(Exception):
    """File tidak dapat dibaca sebagai XLSX."""


def indeks_kolom(ref):
    """Indeks kolom 0-based dari referensi sel, mis. "A1" -> 0, "AB12" -> 27."""
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + (ord(ch.upper()) - 64)
    return n - 1


def huruf_kolom(indeks):
    """Huruf kolom dari indeks 0-based, mis. 0 -> "A", 27 -> "AB"."""
    huruf = ""
    n = indeks + 1
    while n:
        n, sisa = divmod(n - 1, 26)
        huruf = chr(65 + sisa) + huruf
    return huruf


def _buka(path):
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise XlsxError(f"Bukan file .xlsx yang valid: {exc}") from exc


def _xml(z, nama):
    try:
        return fromstring(z.read(nama))  # nosec B314
    except KeyError as exc:
        raise XlsxError(f"Bagian {nama} tidak ada di file xlsx.") from exc
    except ParseError as exc:
        raise XlsxError(f"Bagian {nama} rusak: {exc}") from exc


def _peta_workbook(z):
    """Kembalikan ({nama_sheet: path_xml}, path_shared_strings_atau_None)."""
    workbook = _xml(z, "xl/workbook.xml")
    rels = _xml(z, "xl/_rels/workbook.xml.rels")

    def path_target(target):
        return target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))

    target_per_id = {}
    shared_strings = None
    for rel in rels.iter(_PKG_REL):
        target_per_id[rel.get("Id")] = path_target(rel.get("Target"))
        if rel.get("Type", "").endswith("/sharedStrings"):
            shared_strings = path_target(rel.get("Target"))

    sheets = {s.get("name"): target_per_id[s.get(_REL_ID)] for s in workbook.iter(_MAIN + "sheet")}
    return sheets, shared_strings


def _teks(el):
    """Gabungkan teks dari <si>/<is>, termasuk rich text <r>, tanpa teks fonetik."""
    bagian = []
    for child in el:
        if child.tag == _T:
            bagian.append(child.text or "")
        elif child.tag == _R:
            bagian.extend(t.text or "" for t in child.iter(_T))
    return "".join(bagian)


def _baca_shared_strings(z, path):
    if path is None or path not in z.namelist():
        return []
    hasil = []
    with z.open(path) as f:
        for _, el in iterparse(f):  # nosec B314
            if el.tag == _MAIN + "si":
                hasil.append(_teks(el))
                el.clear()
    return hasil


def _nilai_sel(c, shared_strings):
    tipe = c.get("t", "n")
    if tipe == "inlineStr":
        el = c.find(_IS)
        return _teks(el) if el is not None else None
    v = c.find(_V)
    if v is None or v.text is None:
        return None
    if tipe == "s":
        return shared_strings[int(v.text)]
    if tipe == "n":
        try:
            return int(v.text)
        except ValueError:
            return float(v.text)
    if tipe == "b":
        return v.text == "1"
    return v.text  # str (hasil formula), e (error), d (tanggal ISO)


def daftar_sheet(path):
    """Nama-nama sheet sesuai urutan di workbook."""
    with _buka(path) as z:
        return list(_peta_workbook(z)[0])


def iter_baris(path, sheet, kolom=None):
    """Yield (nomor_baris, {indeks_kolom: nilai}) untuk setiap baris di sheet.

    `kolom` adalah set indeks kolom yang diambil; None berarti semua kolom.
    Sel kosong tidak disertakan dalam dict. Gunakan bersama
    `contextlib.closing` bila iterasi dihentikan sebelum selesai agar file
    ditutup segera.
    """
    with _buka(path) as z:
        sheets, path_shared = _peta_workbook(z)
        if sheet not in sheets:
            raise XlsxError(f"Sheet {sheet!r} tidak ada. Sheet tersedia: {list(sheets)}")
        shared_strings = _baca_shared_strings(z, path_shared)

        with z.open(sheets[sheet]) as f:
            nomor = 0
            try:
                for _, el in iterparse(f):  # nosec B314
                    if el.tag != _ROW:
                        continue
                    nomor = int(el.get("r", nomor + 1))
                    sel = {}
                    posisi = -1
                    for c in el.iter(_C):
                        ref = c.get("r")
                        posisi = indeks_kolom(ref) if ref else posisi + 1
                        if kolom is not None and posisi not in kolom:
                            continue
                        nilai = _nilai_sel(c, shared_strings)
                        if nilai is not None:
                            sel[posisi] = nilai
                    el.clear()
                    yield nomor, sel
            except ParseError as exc:
                raise XlsxError(f"Sheet {sheet!r} rusak: {exc}") from exc
